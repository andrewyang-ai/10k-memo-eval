"""Extract each 10-K PDF to text with [PAGE n] markers (n = 1-based PDF page index)."""
import sys, pathlib
from pypdf import PdfReader

root = pathlib.Path(sys.argv[1])  # the project folder; PDFs live in filings/
out = root / "extracted"
out.mkdir(exist_ok=True)
for pdf in sorted((root / "filings").glob("*.pdf")):
    r = PdfReader(str(pdf))
    parts = []
    for i, p in enumerate(r.pages, 1):
        parts.append(f"\n[PAGE {i}]\n" + (p.extract_text() or ""))
    text = "".join(parts)
    (out / f"{pdf.stem}.txt").write_text(text)
    words = len(text.split())
    print(f"{pdf.stem:45s} pages={len(r.pages):4d} words={words:7d} est_tokens~{int(words*1.35):7d}")
