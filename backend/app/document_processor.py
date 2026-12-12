import fitz
from defusedxml import ElementTree

def extract(data: bytes, filename: str):
    if filename.lower().endswith(".pdf"):
        with fitz.open(stream=data, filetype="pdf") as doc:
            return [{"locator": str(i+1), "text": p.get_text(sort=True)} for i,p in enumerate(doc)]
    if filename.lower().endswith(".xml"):
        root = ElementTree.fromstring(data)
        return [{"locator": "XML document", "text": " ".join(root.itertext())}]
    raise ValueError("Only PDF and XML are supported")
