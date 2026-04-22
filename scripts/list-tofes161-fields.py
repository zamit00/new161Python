#!/usr/bin/env python3
"""
מזהה ומדפיס רשימת שדות מתוך קובץ PDF (טופס 161).

שימוש:
  python scripts/list-tofes161-fields.py
  python scripts/list-tofes161-fields.py path/to/file.pdf
  python scripts/list-tofes161-fields.py path/to/file.pdf --json
  python scripts/list-tofes161-fields.py path/to/file.pdf --fill-index 10 --text 7846402
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "161JasonFiles" / "tofes-161-1-2.pdf"


def collect_pypdf_fields(pdf_path: Path) -> list[dict[str, Any]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf לא מותקן. התקן עם: pip install pypdf") from exc

    reader = PdfReader(str(pdf_path))
    fields = reader.get_fields() or {}
    rows: list[dict[str, Any]] = []

    for name, raw in fields.items():
        ft = raw.get("/FT")
        value = raw.get("/V")
        alt_name = raw.get("/TU")
        page_obj = raw.get("/P")
        page_index = None

        if page_obj is not None:
            try:
                page_index = next(i for i, page in enumerate(reader.pages) if page.indirect_reference == page_obj)
            except StopIteration:
                page_index = None

        rows.append(
            {
                "name": str(name),
                "source": "pypdf",
                "field_type": str(ft) if ft is not None else "",
                "value": str(value) if value is not None else "",
                "alt_name": str(alt_name) if alt_name is not None else "",
                "page": page_index,
            }
        )

    return rows


def collect_pymupdf_widgets(pdf_path: Path) -> list[dict[str, Any]]:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("PyMuPDF לא מותקן. התקן עם: pip install pymupdf") from exc

    doc = fitz.open(pdf_path)
    rows: list[dict[str, Any]] = []

    for page_index, page in enumerate(doc):
        widget = page.first_widget
        while widget:
            rows.append(
                {
                    "name": widget.field_name or "",
                    "source": "pymupdf",
                    "field_type": str(widget.field_type_string or ""),
                    "value": "" if widget.field_value is None else str(widget.field_value),
                    "alt_name": "",
                    "page": page_index,
                    "rect": [round(v, 2) for v in widget.rect],
                }
            )
            widget = widget.next

    doc.close()
    return rows


def collect_pymupdf_links_annotations(pdf_path: Path) -> list[dict[str, Any]]:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("PyMuPDF לא מותקן. התקן עם: pip install pymupdf") from exc

    doc = fitz.open(pdf_path)
    rows: list[dict[str, Any]] = []

    for page_index, page in enumerate(doc):
        links = page.get_links()
        for idx, link in enumerate(links, start=1):
            rows.append(
                {
                    "name": f"link_{page_index + 1}_{idx}",
                    "source": "pymupdf-link",
                    "field_type": "LINK",
                    "value": str(link.get("uri") or link.get("page") or ""),
                    "alt_name": "",
                    "page": page_index,
                    "rect": [round(v, 2) for v in link.get("from", [])],
                }
            )

        annot = page.first_annot
        annot_idx = 0
        while annot:
            annot_idx += 1
            rows.append(
                {
                    "name": f"annot_{page_index + 1}_{annot_idx}",
                    "source": "pymupdf-annot",
                    "field_type": str(annot.type[1] if isinstance(annot.type, tuple) else "ANNOT"),
                    "value": str(annot.info.get("content", "") if annot.info else ""),
                    "alt_name": str(annot.info.get("title", "") if annot.info else ""),
                    "page": page_index,
                    "rect": [round(v, 2) for v in annot.rect],
                }
            )
            annot = annot.next

    doc.close()
    return rows


def _is_label_word(word: dict[str, Any]) -> bool:
    text = str(word.get("text", "")).strip()
    if not text:
        return False
    if len(text) <= 1 and text not in {"ת", "ז"}:
        return False
    if text.isdigit():
        return False
    # Hebrew / latin labels, includes punctuation usually found in form labels.
    return bool(re.search(r"[A-Za-z\u0590-\u05FF]", text))


def collect_pdfplumber_visual_fields(pdf_path: Path) -> list[dict[str, Any]]:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("pdfplumber לא מותקן. התקן עם: pip install pdfplumber") from exc

    rows: list[dict[str, Any]] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page_index, page in enumerate(pdf.pages):
            words = page.extract_words() or []
            label_words = [w for w in words if _is_label_word(w)]
            # Heuristic: long horizontal lines / rectangles likely represent fillable areas.
            lines = page.lines or []
            rects = page.rects or []

            candidates: list[dict[str, Any]] = []

            for line in lines:
                x0 = float(line.get("x0", 0))
                x1 = float(line.get("x1", 0))
                y0 = float(line.get("y0", 0))
                y1 = float(line.get("y1", 0))
                width = abs(x1 - x0)
                height = abs(y1 - y0)
                if width >= 35 and height <= 2.5:
                    candidates.append({"x0": min(x0, x1), "x1": max(x0, x1), "top": float(line.get("top", 0))})

            for rect in rects:
                x0 = float(rect.get("x0", 0))
                x1 = float(rect.get("x1", 0))
                top = float(rect.get("top", 0))
                bottom = float(rect.get("bottom", top))
                w = abs(x1 - x0)
                h = abs(bottom - top)
                if w >= 20 and h >= 8:
                    candidates.append({"x0": min(x0, x1), "x1": max(x0, x1), "top": top})

            for idx, c in enumerate(candidates, start=1):
                # closest label on same row (or near row), typically to the left in Hebrew forms.
                near = []
                for w in label_words:
                    w_top = float(w.get("top", 0))
                    if abs(w_top - c["top"]) <= 12:
                        near.append(w)
                near.sort(key=lambda w: abs(float(w.get("x1", 0)) - c["x0"]))
                label = near[0]["text"] if near else f"visual_field_{page_index + 1}_{idx}"

                rows.append(
                    {
                        "name": str(label).strip(),
                        "source": "pdfplumber-visual",
                        "field_type": "VISUAL_FIELD",
                        "value": "",
                        "alt_name": "",
                        "page": page_index,
                        "rect": [round(c["x0"], 2), round(c["top"], 2), round(c["x1"], 2), round(c["top"], 2)],
                    }
                )

    return rows


def dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        key = (
            row.get("name", ""),
            row.get("field_type", ""),
            row.get("page", None),
            row.get("source", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def print_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("לא נמצאו שדות טופס.")
        return

    cols = ["#", "name", "type", "page", "source", "value"]
    data = []
    for i, row in enumerate(rows, start=1):
        data.append(
            [
                str(i),
                str(row.get("name", "")),
                str(row.get("field_type", "")),
                "" if row.get("page") is None else str(int(row["page"]) + 1),
                str(row.get("source", "")),
                str(row.get("value", "")),
            ]
        )

    widths = [len(c) for c in cols]
    for line in data:
        widths = [max(w, len(v)) for w, v in zip(widths, line)]

    def fmt_row(values: list[str]) -> str:
        return " | ".join(v.ljust(widths[i]) for i, v in enumerate(values))

    print(fmt_row(cols))
    print("-+-".join("-" * w for w in widths))
    for line in data:
        print(fmt_row(line))


def fill_visual_field(
    pdf_path: Path,
    rows: list[dict[str, Any]],
    index_1based: int,
    text: str,
    output_path: Path | None = None,
) -> Path:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("PyMuPDF לא מותקן. התקן עם: pip install pymupdf") from exc

    if index_1based < 1 or index_1based > len(rows):
        raise RuntimeError(f"fill-index לא חוקי: {index_1based} (טווח: 1..{len(rows)})")

    row = rows[index_1based - 1]
    if row.get("field_type") != "VISUAL_FIELD":
        raise RuntimeError(f"שורה #{index_1based} אינה VISUAL_FIELD ולכן לא ניתן למלא אותה אוטומטית.")

    rect = row.get("rect")
    if not isinstance(rect, list) or len(rect) < 4:
        raise RuntimeError(f"שורה #{index_1based} ללא rect תקין.")

    page_index = int(row.get("page", 0))
    x0, y0, x1, y1 = [float(v) for v in rect[:4]]
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0 if y1 != y0 else y0

    doc = fitz.open(pdf_path)
    if page_index < 0 or page_index >= len(doc):
        doc.close()
        raise RuntimeError(f"עמוד לא חוקי בשורה #{index_1based}: {page_index + 1}")

    page = doc[page_index]
    font_size = 12.0
    text_width = fitz.get_text_length(text, fontname="helv", fontsize=font_size)
    x_text = cx - (text_width / 2.0)
    y_text = cy

    # קו הוא לרוב גבול תחתון של שדה, לכן מזיזים מעט כלפי מעלה.
    y_text -= 2.5

    page.insert_text(
        fitz.Point(x_text, y_text),
        text,
        fontname="helv",
        fontsize=font_size,
        color=(0, 0, 0),
        overlay=True,
    )

    out = output_path or pdf_path.with_name(f"{pdf_path.stem}-filled-{index_1based}.pdf")
    doc.save(out)
    doc.close()
    return out


def main() -> int:
    args = sys.argv[1:]
    output_json = "--json" in args
    args = [a for a in args if a != "--json"]

    fill_index = None
    fill_text = None
    output_path = None

    i = 0
    positional: list[str] = []
    while i < len(args):
        arg = args[i]
        if arg == "--fill-index":
            if i + 1 >= len(args):
                print("--fill-index דורש מספר אחריו", file=sys.stderr)
                return 1
            try:
                fill_index = int(args[i + 1])
            except ValueError:
                print("--fill-index חייב להיות מספר שלם", file=sys.stderr)
                return 1
            i += 2
            continue
        if arg == "--text":
            if i + 1 >= len(args):
                print("--text דורש מחרוזת אחריו", file=sys.stderr)
                return 1
            fill_text = args[i + 1]
            i += 2
            continue
        if arg == "--out":
            if i + 1 >= len(args):
                print("--out דורש נתיב אחריו", file=sys.stderr)
                return 1
            output_path = Path(args[i + 1]).resolve()
            i += 2
            continue
        positional.append(arg)
        i += 1

    pdf_path = Path(positional[0]).resolve() if positional else DEFAULT_INPUT
    if not pdf_path.exists():
        print(f"קובץ לא נמצא: {pdf_path}", file=sys.stderr)
        return 1

    try:
        rows = []
        rows.extend(collect_pypdf_fields(pdf_path))
        rows.extend(collect_pymupdf_widgets(pdf_path))
        rows.extend(collect_pymupdf_links_annotations(pdf_path))
        rows.extend(collect_pdfplumber_visual_fields(pdf_path))
        rows = dedupe(rows)
    except RuntimeError as err:
        print(str(err), file=sys.stderr)
        return 1

    if fill_index is not None:
        if not fill_text:
            print("כשמשתמשים ב--fill-index חייבים להעביר גם --text", file=sys.stderr)
            return 1
        try:
            out = fill_visual_field(pdf_path, rows, fill_index, fill_text, output_path)
        except RuntimeError as err:
            print(str(err), file=sys.stderr)
            return 1
        print(f"נשמר: {out}")
        print(f"מולא שדה #{fill_index} בטקסט: {fill_text}")
        return 0

    if output_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(f"קובץ: {pdf_path}")
        print(f"נמצאו {len(rows)} שדות.")
        print_table(rows)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
