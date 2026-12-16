import argparse,copy,hashlib,json
from pathlib import Path
from collections import Counter

def fingerprint(r):
    payload={"model":"models/"+r["model"],"content":{"parts":[{"text":"task: search result | title: "+r["document"]+" | text: "+r["text"]}]},"outputDimensionality":r["dimensions"]}
    url="https://generativelanguage.googleapis.com/v1beta/models/"+r["model"]+":embedContent"
    return hashlib.sha256(json.dumps([url,payload],sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def index(rows):
    out={}
    for r in rows:
        if r["id"] in out: raise ValueError("Duplicate ID")
        if hashlib.sha256(r["text"].encode()).hexdigest()!=r["input_sha256"]: raise ValueError("Invalid input hash")
        out[r["id"]]=r
    return out

def plan(old,new):
    a,b=index(old),index(new)
    cached={fingerprint(r) for r in a.values()}
    result={"unchanged":[],"new":[],"modified":[],"stale":[],"reuse":[],"generate":[]}
    for k,r in b.items():
        f=fingerprint(r)
        route="new" if k not in a else ("unchanged" if f==fingerprint(a[k]) else "modified")
        result[route].append(k)
        result["reuse" if f in cached else "generate"].append(k)
    result["stale"]=sorted(a.keys()-b.keys())
    return {k:len(v) for k,v in result.items()}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    rows=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    index(rows); n=len(rows)
    if n<3: raise ValueError("Insufficient records")
    tests=[]
    def test(name,new,expected):
        actual=plan(rows,new)
        tests.append({"name":name,"actual":actual,"expected":expected,"passed":all(actual[k]==v for k,v in expected.items())})
    test("unchanged",rows,{"unchanged":n,"reuse":n,"generate":0,"stale":0})
    new=copy.deepcopy(rows[0]); new["id"]="synthetic-new"; new["document"]="synthetic-publication"
    test("new_publication",rows+[new],{"new":1,"generate":1,"reuse":n})
    changed=copy.deepcopy(rows); changed[0]["text"]+=" Synthetic test modification."
    changed[0]["input_sha256"]=hashlib.sha256(changed[0]["text"].encode()).hexdigest()
    test("modified_content",changed,{"modified":1,"generate":1,"reuse":n-1})
    test("deleted_record",rows[1:],{"stale":1,"generate":0,"reuse":n-1})
    changed=copy.deepcopy(rows)
    for r in changed: r["dimensions"]=512
    test("dimension_change",changed,{"modified":n,"generate":n,"reuse":0})
    changed=copy.deepcopy(rows)
    for r in changed: r["model"]="synthetic-other-model"
    test("model_change",changed,{"modified":n,"generate":n,"reuse":0})
    changed=copy.deepcopy(rows); changed[0]["id"]="synthetic-rekey"
    test("stable_input_new_id",changed,{"new":1,"stale":1,"reuse":n,"generate":0})
    test("reordered_manifest",list(reversed(rows)),{"unchanged":n,"reuse":n,"generate":0})
    summary={"records":n,"tests":len(tests),"passed":sum(t["passed"] for t in tests),"failed":sum(not t["passed"] for t in tests),"api_calls":0,"database_writes":0,"status":"offline_planning_tests_only","limitations":["Synthetic changes only","Assumes old manifest vectors exist; does not inspect live cache","Stale IDs are candidates, not deletion commands","No interruption or database transaction testing"],"details":tests}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="details"},indent=2))
    if summary["failed"]: raise SystemExit(1)
if __name__=="__main__": main()
