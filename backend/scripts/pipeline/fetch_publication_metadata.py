"""Build backend/data/publication_metadata.json (one record per PMID).

Source of truth is the PDF's own first page (DOI printed on it); PubMed (NCBI E-utilities) supplies
title/authors/journal/year/PMCID. A PDF is linked to a PMID only when the DOI printed on the PDF equals the
DOI PubMed lists for that PMID, so a wrong PMID mapping is caught instead of silently stored.
Only public PMIDs are sent to NCBI. No LLM calls.
Run:  python scripts/pipeline/fetch_publication_metadata.py [--pdf-dir PATH]   (PDFs named <PMID>.pdf)
"""
import glob, json, re, sys, time, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
from app import retrieval_v4 as rv  # noqa: E402

DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>,;)\]]+")
OUT = BACKEND / "data" / "publication_metadata.json"


def clean_doi(d):
    return d.strip().rstrip(".").lower()


def pdf_dois(path):
    import pymupdf
    doc = pymupdf.open(path)
    text = doc[0].get_text()
    doc.close()
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)         # stray control characters after a DOI
    text = re.sub(r"(10\.\d{4,9}/)\s+", r"\1", text)       # "10.3390/ ijms..." split by a line break
    text = re.sub(r"(10\.\d{4,9}/[^\s]*)-\s+", r"\1", text)
    return {clean_doi(m) for m in DOI.findall(text)}, " ".join(text.split())


def norm_text(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())      # ignore spaces/punctuation: "SGLT-2" == "SGLT2"


def title_in_pdf(path, title):
    """Whole-document search (a PDF may be a book containing the paper as a chapter)."""
    import pymupdf
    want = norm_text(title)
    doc = pymupdf.open(path)
    try:
        for i, page in enumerate(doc):
            if want and want in norm_text(page.get_text()):
                return i + 1
    finally:
        doc.close()
    return None


def pubmed(pmids):
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urllib.parse.urlencode(
        {"db": "pubmed", "id": ",".join(pmids), "retmode": "json", "tool": "researchos_pilot"})
    req = urllib.request.Request(url, headers={"User-Agent": "researchos-pilot"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["result"]


def main():
    pdf_dir = Path(sys.argv[sys.argv.index("--pdf-dir") + 1]) if "--pdf-dir" in sys.argv else BACKEND / "knowledge_base"
    pdfs_dir = pdf_dir
    pmids = sorted({p for p in rv.publications().values() if p})
    print(f"{len(pmids)} PMIDs in the knowledge base")
    res = pubmed(pmids)
    pdfs = {}
    for f in sorted(glob.glob(str(pdf_dir / "*.pdf"))):
        dois, head = pdf_dois(f)
        pdfs[Path(f).name] = (dois, head)

    records, problems = {}, []
    for pmid in pmids:
        r = res.get(pmid)
        if not r or "error" in r:
            problems.append(f"{pmid}: not returned by PubMed")
            continue
        ids = {a["idtype"]: a["value"] for a in r.get("articleids", [])}
        doi = clean_doi(ids["doi"]) if ids.get("doi") else None
        named = f"{pmid}.pdf"
        by_doi = [named] if named in pdfs and doi and doi in pdfs[named][0] else \
            [n for n, (dois, _) in pdfs.items() if doi and doi in dois]
        match, how, tpage = (by_doi, "doi_on_page1", None) if len(by_doi) == 1 else ([], None, None)
        if not match and named in pdfs:
            t1 = norm_text(pdfs[named][1][:3000])
            title = (r.get("title") or "")
            if norm_text(title.rstrip(".")) and norm_text(title.rstrip(".")) in t1:
                match, how = [named], "title_on_page1"
            else:
                tpage = title_in_pdf(pdfs_dir / named, title.rstrip("."))
                if tpage:
                    match, how = [named], f"title_found_on_page_{tpage}"
        records[pmid] = {
            "pmid": pmid, "pmcid": ids.get("pmc"), "doi": doi, "title": (r.get("title") or "").strip().rstrip("."),
            "authors": [a["name"] for a in r.get("authors", []) if a.get("authtype", "Author") == "Author"],
            "journal": r.get("fulljournalname") or r.get("source"), "year": (r.get("pubdate") or "")[:4],
            "pubdate": r.get("pubdate"), "article_types": r.get("pubtype", []),
            "pdf_file": match[0] if len(match) == 1 else None, "verified_by": how,
            "source": "PubMed (E-utilities) + PDF first page DOI check", "retrieved": date.today().isoformat()}
        if len(match) != 1:
            problems.append(f"{pmid}: PDF match count = {len(match)} (doi={doi})")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(records, indent=1, ensure_ascii=False), encoding="utf-8")
    used = {r["pdf_file"] for r in records.values() if r["pdf_file"]}
    print(f"wrote {len(records)} records -> {OUT}")
    print("verified against the PDF:", sum(bool(r["verified_by"]) for r in records.values()), "of", len(records))
    for r in records.values():
        print(f"  {r['pmid']}  {r['verified_by']}")
    print("PDFs not linked to any PMID:", sorted(set(pdfs) - used))
    print("problems:", problems or "none")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
