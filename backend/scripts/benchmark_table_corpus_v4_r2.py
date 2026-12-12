"""Offline per-table regression benchmark; original XML remains immutable."""
import argparse,hashlib,json,re,subprocess,sys,time
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
from audit_scientific_tables_scoped_v4 import audit,index,tag,txt

SCRIPTS=Path(__file__).resolve().parent
APPROVED_HASH="af6be47e4c7f7fced07ed56e79a1b0287ddc7ac35fcd9a44b7262222d548b3e6"
APPROVED_KEYS="ACE|α-SMA|ARB|ARNI|AT1|CKD|DNMT|ECM|HDAC|HFpEF|HMT|IHC|IL|lncRNA|LOX|MAPK|miRNA|MRA|n-c RNAs|PDGF|PDGFR-α|RAAS|ROCK|SCD|SGLT2|SIRT|SMAD|SRF|TAZ|TGF-β|TNF-α|Wnt|YAP".split("|")
SUB=str.maketrans("0123456789+-−","₀₁₂₃₄₅₆₇₈₉₊₋₋")
SUP=str.maketrans("0123456789+-−","⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")
def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
def load(path): return json.loads(path.read_text(encoding="utf-8-sig"))
def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def render(e):
    """Conservative markup rendering. Never infer formula semantics."""
    parts=[e.text or ""]
    for c in e:
        v=render(c)
        if tag(c) in ("sub","sup"):
            if re.fullmatch(r"[0-9+−-]+",v):
                v=v.translate(SUB if tag(c)=="sub" else SUP)
            else:
                v=("_(" if tag(c)=="sub" else "^(")+v+")"
        parts.extend([v,c.tail or ""])
    return "".join(parts)
def run(script,args,folder):
    proc=subprocess.run([sys.executable,str(SCRIPTS/script),*map(str,args)],capture_output=True,encoding="utf-8",errors="replace",timeout=300)
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"run.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
    if proc.returncode: raise RuntimeError(script+" failed; inspect run.log")
    return load(folder/"summary.json")
def dictionary(t,nodes,digest):
    if t["issues"]!=["Column header hierarchy requires review"] or t["columns"]!=2:
        return None
    cells={c["cell_id"]:c for c in t["cells"]}
    if any(c["rowspan"]!=1 or c["colspan"]!=1 for c in cells.values()): return None
    pairs=[]
    for i,row in enumerate(t["grid"]):
        if len(row)!=2 or any(x not in cells for x in row): return None
        k,v=[cells[x]["text"] for x in row]
        if not k or not v or len(k)>32 or not any(c.isalpha() for c in k) or len(v.split())<2: return None
        if any(x not in nodes or txt(nodes[x])!=cells[x]["text"] for x in row): raise ValueError("Dictionary source mismatch")
        pairs.append({"key":k,"definition":v,"row":i,"source_cell_ids":row,"source_xml_sha256":digest,"table_path":t["table_path"],"scope":"document","embed_candidate":False})
    if len({p["key"] for p in pairs})!=len(pairs): return None
    if {x for p in pairs for x in p["source_cell_ids"]}!=set(cells): raise ValueError("Dictionary cell coverage mismatch")
    # Conservative candidate detection is not sufficient to exclude scientific evidence.
    approved=digest==APPROVED_HASH and [p["key"] for p in pairs]==APPROVED_KEYS
    return {"status":"terminology_preserved" if approved else "dictionary_candidate_review","records":pairs,"approval":"reviewed_source_hash_and_key_sequence" if approved else "manual_review_required"}
def normalize(chunks,nodes,registry):
    reviews=[]; changes=0
    for c in chunks:
        lines=[]; fields=[]
        for f in c["fields"]:
            e=nodes[f["cell_id"]]
            value=render(e).strip()
            hs=[render(nodes[h]).strip() for h in f["header_cell_ids"]]
            fields.append(dict(f,normalized_value=value,normalized_header_path=hs))
            lines.append(" > ".join(hs)+": "+value)
            if value!=f["value"]: changes+=1
            for path in [f["cell_id"],*f["header_cell_ids"]]:
                n=nodes[path]
                if any(tag(x) in ("inline-formula","disp-formula","math","alternatives") for x in n.iter()):
                    reviews.append(path)
        # Retain the original caption and row, with a separate normalized representation.
        old_body="\n".join(" > ".join(f["header_path"])+": "+f["value"] for f in c["fields"])
        if not c["text"].endswith(old_body): raise ValueError("Original serialization mismatch")
        normalized=c["text"][:-len(old_body)]+"\n".join(lines)
        suffix=c["embedding_text"][len(c["text"]):]
        values="\n".join(f["value"] for f in c["fields"])
        local={d["key"] for d in c["context_definitions"]}
        matched=[d for d in registry if d["key"] not in local and re.search(r"(?<!\w)"+re.escape(d["key"])+r"(?!\w)",values)]
        extra="\n".join(d["key"]+": "+d["definition"] for d in matched)
        c["normalized_fields"]=fields
        c["normalized_text"]=normalized
        c["document_definitions"]=matched
        c["normalized_embedding_text"]=normalized+suffix+("\n\nDocument terminology:\n"+extra if extra else "")
        c["normalized_embedding_text_sha256"]=sha(c["normalized_embedding_text"])
        c["normalization_version"]="inline-markup-1"
        c["normalization_status"]="pending_semantic_review"
    return changes,sorted(set(reviews))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xml-dir",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--pmc")
    a=p.parse_args()
    files=sorted(x for x in a.xml_dir.glob("*.xml") if not a.pmc or x.stem==a.pmc)
    if not files: p.error("No matching XML files")
    a.output.mkdir(parents=True,exist_ok=False)
    docs=[]; start=time.perf_counter()
    for xml in files:
        doc=a.output/xml.stem
        report={"document":xml.stem,"tables":[],"unsupported_wrappers":[],"inventory":None}
        try:
            nodes={}; root=ET.parse(xml).getroot(); index(root,f"/{tag(root)}[1]",nodes)
            digest=hashlib.sha256(xml.read_bytes()).hexdigest()
            source={p for p,e in nodes.items() if tag(e)=="table"}
            wrappers={p for p,e in nodes.items() if tag(e)=="table-wrap"}
            report["inventory"]=len(source)
            report["unsupported_wrappers"]=sorted(w for w in wrappers if not any(t.startswith(w+"/") for t in source))
            if source:
                base=doc/"table_reconstruction"
                run("reconstruct_scientific_tables_v4.py",["--xml",xml,"--output",base],base)
                tables=load(base/"reconstructed_tables.json")
                if Counter(t["table_path"] for t in tables)!=Counter(source): raise ValueError("Table inventory mismatch")
                registry=[]; routes={}
                for t in tables:
                    try:
                        d=dictionary(t,nodes,digest)
                        if d:
                            routes[t["table_path"]]=d
                            if d["status"]=="terminology_preserved": registry.extend(d["records"])
                    except Exception as e:
                        routes[t["table_path"]]={"status":"review_required","error":str(e)}
                save(doc/"terminology_registry.json",registry)
                for i,t in enumerate(tables):
                    pilot=doc/("table_%03d"%(i+1))
                    r={"table_id":t["table_id"],"table_path":t["table_path"],"physical_cells":t["physical_cell_count"],"status":"review_required"}
                    try:
                        if t["table_path"] in routes:
                            r.update(routes[t["table_path"]])
                        elif t["issues"]:
                            r["issues"]=t["issues"]
                        else:
                            rec=pilot/"table_reconstruction"
                            save(rec/"reconstructed_tables.json",[t])
                            assoc=pilot/"table_context_association"; enrich=pilot/"table_context_enrichment"; out=pilot/"scientific_table_chunks"
                            stages=[("associate_table_context_v4.py",["--input",rec,"--output",assoc],assoc),("enrich_table_context_v4.py",["--input",assoc,"--output",enrich],enrich),("chunk_scientific_tables_v4.py",["--pilot",pilot],out)]
                            for script,args,folder in stages:
                                s=run(script,args,folder)
                                if s["status"]!="structural_checks_passed": raise ValueError(script+" review_required")
                            result=audit(xml,pilot,t["table_path"])
                            save(pilot/"scientific_table_audit"/"summary.json",result)
                            r.update(result)
                            if result["status"]=="structural_checks_passed":
                                chunks=load(out/"chunks.json")
                                changes,review=normalize(chunks,nodes,registry)
                                save(out/"chunks_normalized.json",chunks)
                                r.update(normalized_field_occurrences=changes,formula_review_paths=review,normalized_embedding_words=sum(len(c["normalized_embedding_text"].split()) for c in chunks),oversize_chunks=sum(len(c["normalized_embedding_text"].split())>260 for c in chunks))
                    except Exception as e:
                        r["status"]="review_required"; r["error"]=str(e)
                    save(pilot/"report.json",r); report["tables"].append(r)
        except Exception as e: report["error"]=str(e)
        docs.append(report); save(doc/"report.json",report)
        print(xml.stem,dict(Counter(t["status"] for t in report["tables"])),flush=True)
    all_tables=[t for d in docs for t in d["tables"]]
    passed=[t for t in all_tables if t["status"]=="structural_checks_passed"]
    terms=[t for t in all_tables if t["status"]=="terminology_preserved"]
    inventory=sum(d["inventory"] or 0 for d in docs)
    summary={"documents":len(docs),"source_tables":inventory,"unknown_inventory_documents":sum(d["inventory"] is None for d in docs),"document_errors":sum("error" in d for d in docs),"unsupported_wrappers":sum(len(d["unsupported_wrappers"]) for d in docs),"table_statuses":dict(Counter(t["status"] for t in all_tables)),"unaccounted_tables":inventory-len(all_tables),"validated_scientific_tables":len(passed),"validated_terminology_tables":len(terms),"scientific_chunks":sum(t["chunks"] for t in passed),"scientific_source_data_cells":sum(t["source_data_cells"] for t in passed),"scientific_covered_data_cells":sum(t["covered_data_cells"] for t in passed),"terminology_records":sum(len(t["records"]) for t in terms),"terminology_cells":sum(t["physical_cells"] for t in terms),"notation_review_records":sum(len(t["review"]) for t in passed),"normalized_field_occurrences":sum(t["normalized_field_occurrences"] for t in passed),"formula_review_paths":sum(len(t["formula_review_paths"]) for t in passed),"normalized_embedding_words":sum(t["normalized_embedding_words"] for t in passed),"oversize_chunks":sum(t["oversize_chunks"] for t in passed),"seconds":time.perf_counter()-start,"limitations":["Dictionary candidates require approval; only reviewed source hash and key sequence approved","Normalization is a candidate representation, not independent semantic validation","Document terminology matching is lexical and requires review","Table-specific footnotes and descriptive evidence definitions remain unresolved","No embeddings or database writes"],"documents_detail":docs}
    save(a.output/"summary.json",summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="documents_detail"},indent=2))
if __name__=="__main__": main()
