import json, hashlib, argparse, xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter

def digest(b): return hashlib.sha256(b).hexdigest()
def read(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def require(ok,msg):
    if not ok: raise ValueError(msg)

def prepare(pilot,xml,pdf):
    chunks=read(pilot/'unified_final_v4_r3/chunks.json')
    parents=read(pilot/'unified_final_v4_r3/parents.json')
    figures=read(pilot/'visual_interpretation_v4_r3/interpretations.json')
    xhash=digest(xml.read_bytes()); phash=digest(pdf.read_bytes())
    require(len(chunks)==142 and len(parents)==37 and len(figures)==11,'Unexpected release counts')
    root=ET.parse(xml).getroot(); pub='PMC13332116'; kb='research_kb_v4'
    scope={'publication_id':pub,'knowledge_base_id':kb,'support_release':'v4-unified-r3'}
    out={}
    def add(col,key,body):
        row={**scope,'_id':digest(f'{kb}:{pub}:{col}:{key}'.encode()),'production_approved':False,**body}
        out.setdefault(col,[]).append(row)
    add('publications_v4',pub,{'title':' '.join(''.join(root.find('.//article-title').itertext()).split()),'pdf_sha256':phash,'xml_sha256':xhash,'source_file':pdf.name,'chunk_count':142})
    for p in parents:
        pid=p['id']; children=[c['id'] for c in chunks if c['source_record'].get('parent_id')==pid]
        add('sections_v4',pid,{'parent_id':pid,'child_ids':children,'source_record':p})
    for t in root.iter('table-wrap'):
        tid=t.get('id'); rows=[c['id'] for c in chunks if c['kind']=='scientific_table_row' and c['source_record'].get('table_id')==tid]
        add('tables_v4',tid,{'table_id':tid,'row_chunk_ids':rows,'raw_xml':ET.tostring(t,encoding='unicode'),'xml_sha256':xhash})
    require(len(out['tables_v4'])==2 and sum(len(t['row_chunk_ids']) for t in out['tables_v4'])==48,'Table link mismatch')
    counts=Counter()
    for f in figures:
        fid=f['figure_id']; require(f['pdf_sha256']==phash and f['xml_sha256']==xhash,'Figure source mismatch')
        asset=pilot/'visual_assets_reconstructed_v4_r2'/f['asset']['file']
        require(asset.is_file() and digest(asset.read_bytes())==f['asset']['sha256'],'Missing or changed figure asset: '+str(asset))
        add('figures_v4',fid,{'figure_id':fid,'source_record':f,'verification_status':'pending_visual_review','embed_candidate':False})
        counts['panels']+=len(f['panels'])
        for panel in f['panels']:
            for k,v in panel['candidates'].items():
                if isinstance(v,list): counts[k]+=len(v)
        reviews=[{'panel':None,'record':r} for r in f['review']]
        for p in f['panels']:
            reviews.extend({'panel':p['panel'],'record':r} for r in p['review'])
        for i,r in enumerate(reviews): add('deferred_v4',f'{fid}:{i}',{'figure_id':fid,'review':r,'reason':'pending_visual_review'})
    for i,s in enumerate(root.iter('supplementary-material')):
        links=[v for e in s.iter() for k,v in e.attrib.items() if k.endswith('}href') or k=='href']
        add('supplementary_v4',str(i),{'reference_id':s.get('id'),'links':links,'raw_xml':ET.tostring(s,encoding='unicode'),'status':'attachment_content_pending','embed_candidate':False})
    require(counts['panels']==60 and len(out.get('deferred_v4',[]))==26 and len(out['supplementary_v4'])==2,'Evidence count mismatch')
    add('ingestion_jobs_v4','support-r3',{'status':'supporting_records_stored','visual_verification':'pending','supplementary_content':'pending','chunk_count':142})
    return scope,out,chunks,counts

def main():
    from getpass import getpass
    from urllib.parse import quote_plus
    from pymongo import MongoClient,ReplaceOne
    from bson import BSON
    p=argparse.ArgumentParser(); p.add_argument('--pilot',type=Path,required=True); p.add_argument('--xml',type=Path,required=True); p.add_argument('--pdf',type=Path,required=True); p.add_argument('--apply',action='store_true'); a=p.parse_args()
    scope,out,chunks,counts=prepare(a.pilot,a.xml,a.pdf)
    for rows in out.values():
        require(len({r['_id'] for r in rows})==len(rows),'Duplicate IDs')
        for r in rows: require(len(BSON.encode(r))<16*1024*1024,'Oversize record')
    print(json.dumps({'planned_records':{k:len(v) for k,v in out.items()},'visual_counts':dict(counts)},indent=2))
    if not a.apply: return
    password=quote_plus(getpass('MongoDB password: '))
    with MongoClient(f'mongodb+srv://researchos_v4_user:{password}@researchos-v4-final.uqtailx.mongodb.net/?retryWrites=true&w=majority',serverSelectionTimeoutMS=15000) as client:
        db=client['researchos']; client.admin.command('ping')
        q={k:scope[k] for k in ('publication_id','knowledge_base_id')}
        def check_chunks(session=None):
            actual=list(db.chunks_v4.find(q,{'chunk_id':1,'embedding_input_sha256':1,'release_version':1},session=session))
            require(len(actual)==142 and {r['chunk_id']:r['embedding_input_sha256'] for r in actual}=={c['id']:digest(c['embedding_text_candidate'].encode()) for c in chunks} and all(r['release_version']=='v4-unified-r3' for r in actual),'Stored chunk release mismatch')
        check_chunks()
        if input('Type INGEST to confirm: ').strip()!='INGEST': return
        def sync(session):
            check_chunks(session)
            for col,rows in out.items():
                expected={r['_id']:r for r in rows}
                existing=list(db[col].find(q,session=session))
                require(all(r['_id'] in expected and r==expected[r['_id']] for r in existing),'Unexpected existing supporting records in '+col)
                db[col].bulk_write([ReplaceOne({'_id':r['_id'],**q},r,upsert=True) for r in rows],session=session)
                require({r['_id']:r for r in db[col].find(q,session=session)}==expected,'Readback mismatch '+col)
        with client.start_session() as session: session.with_transaction(sync)
        for col,rows in out.items(): require({r['_id']:r for r in db[col].find(q)}=={r['_id']:r for r in rows},'Postcommit mismatch '+col)
        check_chunks()
        print(json.dumps({'status':'SUPPORTING_INGESTION_SUCCESSFUL','records':{k:len(v) for k,v in out.items()},'chunk_count':142,'embedding_api_calls':0,'visual_verification':'pending','supplementary_content':'pending'},indent=2))
if __name__=='__main__': main()
