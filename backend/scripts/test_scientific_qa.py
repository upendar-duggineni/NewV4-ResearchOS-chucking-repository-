import argparse
import json
from app.scientific_qa import ask

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--kb", default="cardiovascular_kb_001")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument('--memory', action='store_true')
    parser.add_argument('--adaptive', action='store_true')
    parser.add_argument("--document", action="append", help="Restrict to a publication ID; repeat for multiple IDs")
    args = parser.parse_args()
    if args.baseline and (args.memory or args.adaptive):
        parser.error('--baseline and --memory are mutually exclusive')
    print(json.dumps(ask(args.question, args.kb, document_ids=args.document, debug=args.debug, use_agent=not args.baseline, use_memory=args.memory, adaptive=args.adaptive), ensure_ascii=False, indent=2))
