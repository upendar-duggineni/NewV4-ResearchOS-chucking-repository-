import argparse
from app.retrieval import retrieve

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--kb",default="cardiovascular_kb_001")
    parser.add_argument("--limit",type=int,default=5)
    args = parser.parse_args()
    results = retrieve(args.question,args.kb,args.limit)
    print("Retrieved:",len(results))
    for i,c in enumerate(results,1):
        print(f"\n{i}. {c['publication_title']} | PDF page {c['page_start']} | RRF {c['rrf_score']:.5f}")
        print(" ".join(c["text"].split()))
    if not results: print("No matching evidence returned.")

if __name__=="__main__": main()
