"""Print the diagnostics of the latest answered question (or the last N) in a readable form.

  python scripts/show_diagnostics.py          # latest question
  python scripts/show_diagnostics.py 3        # last three
  python scripts/show_diagnostics.py --raw    # latest entry as JSON

Reads backend/logs/diagnostics.jsonl, written by app/diag_v4.py (V4_DIAG=off disables it).
"""
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
PATH = Path(__file__).resolve().parents[1] / "logs" / "diagnostics.jsonl"


def show(e):
    t = e.get("timings", {})
    print("=" * 78)
    print(f"{e.get('ts')}  [{e.get('status')}]  {e.get('question')}")
    print(f"queries ({len(e.get('queries', []))}): " + " | ".join(e.get("queries", [])))
    print(f"time: " + ", ".join(f"{k} {v}s" for k, v in t.items()) +
          f"  | tokens {e.get('tokens')} in {e.get('model_calls')} calls | planner {e.get('planner')} | prompt {e.get('prompt_version')}")
    r = e.get("retrieval") or {}
    print(f"retrieval: {r.get('fused_candidates')} fused candidates, {r.get('removed_as_noise')} removed as noise, "
          f"per-publication cap {r.get('per_publication_cap')}, {len(r.get('not_selected', []))}+ not selected")
    sel = e.get("selected_evidence", [])
    by = {}
    for s in sel:
        by.setdefault(s["pmid"], []).append(s["kind"])
    print(f"selected {len(sel)} passages ({e.get('context_chars')} chars): " +
          ", ".join(f"{p}:{len(k)}" for p, k in sorted(by.items(), key=lambda x: -len(x[1]))))
    q = e.get("quote_checks") or {}
    print(f"quote checks: {q}  | claims drafted {len(e.get('claims_drafted', []))}, "
          f"dropped at quote check {e.get('dropped_verbatim')}, rejected by entailment {len(e.get('rejected_by_entailment', []))}, "
          f"final {len(e.get('final_claims', []))}")
    for c in e.get("claims_drafted", []):
        if not c["kept_after_quote_check"]:
            print(f"  dropped (quotes {[x['check'] for x in c['quotes']] or 'none given'}): {c['text'][:110]}")
    for c in e.get("rejected_by_entailment", []):
        print(f"  rejected by entailment: {c['claim'][:90]}  -- {str(c['reason'])[:100]}")
    for i, c in enumerate(e.get("final_claims", []), 1):
        print(f"  final {i}: [{c['section']}] sources {c['sources']} pmids {c['pmids']} quotes {c['quotes']}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    n = int(args[0]) if args and args[0].isdigit() else 1
    if not PATH.exists():
        sys.exit("No diagnostics yet: answer a question first (answers served from the cache are not recorded).")
    lines = PATH.read_text(encoding="utf-8").splitlines()[-n:]
    for line in lines:
        e = json.loads(line)
        print(json.dumps(e, indent=1, ensure_ascii=False)) if "--raw" in sys.argv else show(e)


if __name__ == "__main__":
    main()
