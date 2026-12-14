import argparse, hashlib, json
from pathlib import Path
from collections import Counter
from PIL import Image

def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(v): return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def save(p,v): p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--pilot',type=Path,required=True)
    p.add_argument('--approvals',type=Path)
    a=p.parse_args()
    src=a.pilot/'visual_interpretation_v4_r3/interpretations.json'
    out=a.pilot/'visual_review_v4'; out.mkdir(exist_ok=True)
    figures=json.loads(src.read_text(encoding='utf-8-sig'))
    rows=[]; counts=Counter()
    for f in figures:
        asset=a.pilot/'visual_assets_reconstructed_v4_r2'/f['asset']['file']
        if sha(asset.read_bytes())!=f['asset']['sha256']: raise ValueError('Asset hash mismatch')
        with Image.open(asset) as im:
            for i,panel in enumerate(f['panels']):
                meta=panel['panel']; box=meta['bbox']
                if not (len(box)==4 and 0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1): raise ValueError('Invalid panel bbox')
                name=sha(canonical([f['figure_id'],i]).encode())[:16]+'.png'
                im.crop((int(box[0]*im.width),int(box[1]*im.height),int(box[2]*im.width),int(box[3]*im.height))).save(out/name)
                for kind,items in panel['candidates'].items():
                    for j,item in enumerate(items):
                        row={'figure_id':f['figure_id'],'panel_index':i,'panel':meta,'kind':kind,'candidate':item,'caption':f['caption'],'asset':f['asset'],'pdf_sha256':f['pdf_sha256'],'xml_sha256':f['xml_sha256'],'review_image':name,'review_image_sha256':sha((out/name).read_bytes()),'candidate_index':j}
                        row['id']=sha(canonical(row).encode()); rows.append(row); counts[kind]+=1
    if len({r['id'] for r in rows})!=len(rows): raise ValueError('Duplicate candidate IDs')
    save(out/'review_records.json',rows)
    template=out/'approvals_template.json'
    if not template.exists(): save(template,[{'id':r['id'],'decision':'pending','reviewer':'','verified_text':'','reason':''} for r in rows])
    approved=[]
    if a.approvals:
        decisions=json.loads(a.approvals.read_text(encoding='utf-8-sig'))
        lookup={r['id']:r for r in rows}
        if len({d['id'] for d in decisions})!=len(decisions): raise ValueError('Duplicate decisions')
        for d in decisions:
            r=lookup[d['id']]
            if d['decision'] not in ('pending','approved','rejected'): raise ValueError('Invalid decision')
            if d['decision']!='approved': continue
            if not all(d.get(k,'').strip() for k in ('reviewer','verified_text','reason')): raise ValueError('Incomplete approval')
            text=d['verified_text'].strip()
            approved.append({'id':sha(canonical([r['id'],text]).encode()),'document':'PMC13332116','kind':'scientific_visual_'+r['kind'],'text':text,'input_sha256':sha(text.encode()),'model':'gemini-embedding-2','dimensions':768,'experimental_only':True,'production_approved':False,'source_record':r,'review_decision':d})
    save(out/'approved_visual_manifest.json',approved)
    summary={'figures':len(figures),'panels':sum(len(f['panels']) for f in figures),'candidate_counts':dict(counts),'review_records':len(rows),'human_approved_candidates':len(approved),'embedding_api_calls':0,'database_writes':0,'production_approved':0}
    save(out/'summary.json',summary); print(json.dumps(summary,indent=2))
if __name__=='__main__': main()
