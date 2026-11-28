import re
from pathlib import Path

try:
    from pypdf import PdfReader  # type: ignore
except Exception:
    PdfReader = None


def _extract_pages_fallback(pdf_path: Path) -> list[str]:
    """Lightweight fallback text extractor when pypdf is unavailable."""
    raw = pdf_path.read_bytes()
    text = raw.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{2,500})\)", text)
    cleaned = " ".join(c for c in chunks if re.search(r"[A-Za-z0-9]", c))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return [cleaned] if cleaned else [""]


def extract_pdf_pages(pdf_path: Path) -> dict:
    """
    Extract text per page from a PDF file.
    Returns:
      {
        "page_count": int,
        "pages": [{"page": 1, "text": "...", "char_count": int, "is_scanned": bool}],
        "is_scanned_only": bool,
        "full_text": str,
      }
    """
    pages_out: list[dict] = []

    if PdfReader is not None:
        reader = PdfReader(str(pdf_path))
        page_texts = [(p.extract_text() or "") for p in reader.pages]
    else:
        page_texts = _extract_pages_fallback(pdf_path)

    for idx, p_text in enumerate(page_texts, start=1):
        normalized = "\n".join(line.strip() for line in p_text.splitlines() if line.strip())
        alnum_count = sum(ch.isalnum() for ch in normalized)
        is_scanned = alnum_count < 25
        pages_out.append({
            "page": idx,
            "text": normalized,
            "char_count": len(normalized),
            "is_scanned": is_scanned,
        })

    is_scanned_only = len(pages_out) > 0 and all(p["is_scanned"] for p in pages_out)
    combined_parts: list[str] = []
    for p in pages_out:
        if p["is_scanned"]:
            combined_parts.append(f"[Page {p['page']}] [SCANNED_PDF_OCR_REQUIRED: Minimal extractable text]")
        else:
            combined_parts.append(f"[Page {p['page']}]\n{p['text']}")

    return {
        "page_count": len(pages_out),
        "pages": pages_out,
        "is_scanned_only": is_scanned_only,
        "full_text": "\n\n".join(combined_parts).strip(),
    }


def split_multi_invoice_text(full_text: str, base_stem: str) -> list[tuple[str, str, bool]]:
    """
    Split a multi-page or multi-invoice document into separate invoice chunks if multiple
    invoice headers appear.
    Returns list of (virtual_stem, chunk_text, has_scanned_page).
    """
    if not full_text.strip():
        return [(base_stem, "", True)]

    has_scanned = "SCANNED_PDF_OCR_REQUIRED" in full_text
    invoice_header_re = re.compile(
        r"(?im)^(?:invoice\s*(?:no\.?|number|#)|bill\s*(?:no\.?|number|#)|statement\s*(?:no\.?|#))\s*[:#-]?\s*[A-Za-z0-9_-]+"
    )
    matches = list(invoice_header_re.finditer(full_text))

    if len(matches) <= 1:
        return [(base_stem, full_text, has_scanned)]

    chunks: list[tuple[str, str, bool]] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_text)
        section = full_text[start:end].strip()
        if section:
            chunks.append((f"{base_stem}_part{i + 1}", section, "SCANNED_PDF_OCR_REQUIRED" in section))

    return chunks if chunks else [(base_stem, full_text, has_scanned)]