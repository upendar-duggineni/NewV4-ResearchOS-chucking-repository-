"""Quick check that the Gemini key in backend/.env works for BOTH steps the app needs. Costs a few tokens.

  python scripts/check_gemini.py

Never prints the key. Tells you which step fails and why:
  embed    = query search (gemini-embedding-2)
  generate = answer writing (GEMINI_MODEL, the model named in backend/.env)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import retrieval_v4 as rv  # noqa: E402

cfg = rv.cfg()
model = cfg.get("GEMINI_MODEL") or "gemini-2.5-flash"
print(f"key set: {bool(cfg.get('GEMINI_API_KEY'))} | answer model: {model} | provider: {cfg.get('V4_LLM_PROVIDER') or 'gemini'}")


def explain(exc):
    t = str(exc)
    if "spending cap" in t:
        return "monthly spending cap reached (aistudio.google.com/spend)"
    if "RESOURCE_EXHAUSTED" in t or "429" in t[:40]:
        return "quota exhausted for this project/model (check plan, billing and rate limits in Google AI Studio)"
    if "403" in t[:60] or "PERMISSION_DENIED" in t or "401" in t[:60] or "UNAUTHENTICATED" in t:
        return "key rejected (wrong key, or billing/API not enabled for its project)"
    if "404" in t[:60] or "NOT_FOUND" in t:
        return "model name not available: fix GEMINI_MODEL in backend/.env"
    if "503" in t[:60] or "UNAVAILABLE" in t:
        return "Google is overloaded right now: try again in a minute"
    return t[:160].replace("\n", " ")


ok = True
for name, fn in (("embed", lambda: f"OK ({len(rv.embed('test'))} dimensions)"),
                 ("generate", lambda: "OK (" + rv._ai().models.generate_content(model=model, contents="Say OK").text.strip()[:20] + ")")):
    try:
        print(f"{name:9}{fn()}")
    except Exception as exc:  # noqa: BLE001 - report any failure
        ok = False
        print(f"{name:9}FAILED - {explain(exc)}")
print("READY" if ok else "NOT READY: the app cannot answer questions until both steps pass")
sys.exit(0 if ok else 1)
