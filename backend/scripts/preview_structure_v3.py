import argparse
import json
from pathlib import Path
from app.scientific_extraction_v31 import extract_pdf
from app.scientific_structure_v3 import reconstruct

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", action="append", type=Path)
    parser.add_argument("--input", type=Path, default=Path("knowledge_base"))
    parser.add_argument("--output", type=Path, default=Path("data/structure_v3"))
    args = parser.parse_args()
    paths = args.pdf or sorted(args.input.glob("*.pdf"))
    if not paths:
        parser.error("No PDFs found")
    args.output.mkdir(parents=True, exist_ok=True)
    summary = []
    for i,path in enumerate(paths,1):
        doc = reconstruct(extract_pdf(path))
        paragraphs = [p for s in doc["sections"] for p in s["paragraphs"]]
        row = {"filename":path.name,"sections":[s["heading"] for s in doc["sections"]],"paragraphs":len(paragraphs),"captions":sum(p["kind"]=="caption" for p in paragraphs),"cross_page_joins":sum("cross_page_join_review" in p["flags"] for p in paragraphs),"excluded":len(doc["excluded"]),"review":len(doc["review"])}
        (args.output / f"{i:02d}_{path.stem}.structure.json").write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding="utf-8")
        summary.append(row)
        print(json.dumps(row,ensure_ascii=True))
    (args.output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")

if __name__ == "__main__":
    main()
