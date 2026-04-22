#!/usr/bin/env python3
"""
מנוע דינמי לסימון טקסט/מספרים על PDF עם שמירה אחת בסוף.

שימוש:
  python scripts/mark-tofes161-original-check.py --info [input.pdf]
  python scripts/mark-tofes161-original-check.py [input.pdf] [output.pdf] [--fields-file fields.json]

אם לא מעבירים --fields-file, יבוצע תרחיש ברירת מחדל תואם התנהגות קודמת
(מספר + שם על עמוד 1).
"""

from __future__ import annotations

import os
import sys
import json
import re
from pathlib import Path
from dataclasses import dataclass

try:
    import fitz  # PyMuPDF
except ImportError as exc:
    print(
        "PyMuPDF לא מותקן. התקן עם: pip install pymupdf",
        file=sys.stderr,
    )
    raise SystemExit(1) from exc


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "161JasonFiles" / "tofes-161-1-2.pdf"

DEFAULT_MARK_CX = 396.0
DEFAULT_MARK_CY_FRAC = 581.0 / 842.0
DEFAULT_MARK_CHAR_SPACE = 4.4
DEFAULT_MARK_NAME = "רמי לוי"
DEFAULT_NAME_CHAR_SPACE = 1.0
DEFAULT_NAME_CY_SHIFT = -20.0
DEFAULT_MARK_DIGIT_PITCH = 0.0
DEFAULT_FONT_SIZE = 12.0
# רוחב תיבה סביב cx למרכוז שם (נקודות PDF). 0 = כבוי. ברירת מחדל ~רוחב משבצת שם קצר.
DEFAULT_NAME_CENTER_BOX = 100.0
HEBREW_RE = re.compile(r"[\u0590-\u05FF]")
DEFAULT_DATA_JSON = ROOT / "161JasonFiles" / "161_024019507.json"


def num_env(name: str, fallback: float) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return fallback
    try:
        return float(value)
    except ValueError:
        return fallback


def str_env(name: str, fallback: str) -> str:
    value = os.getenv(name)
    return fallback if value is None or value == "" else str(value)


def optional_positive_num_env(name: str) -> float | None:
    value = os.getenv(name)
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def optional_center_box_width(name: str, fallback: float) -> float | None:
    """אם fallback או env <= 0 — מחזיר None (ללא תיבת מירכוז)."""
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        w = fallback
    else:
        try:
            w = float(raw)
        except ValueError:
            w = fallback
    return None if w <= 0 else w


def contains_hebrew(text: str) -> bool:
    return bool(HEBREW_RE.search(text or ""))


def normalize_hebrew_for_rendering(text: str) -> str:
    """
    PyMuPDF לא תמיד מפעיל BiDi/RTL, לכן מנסים python-bidi.
    אם הספריה לא מותקנת — מבצעים היפוך בסיסי למחרוזת עברית.
    """
    if not contains_hebrew(text):
        return text
    try:
        from bidi.algorithm import get_display  # type: ignore

        return get_display(text)
    except Exception:
        return text[::-1]


def resolve_hebrew_font_path() -> Path | None:
    candidates = []
    env_font = os.getenv("MARK_HEBREW_FONT")
    if env_font:
        candidates.append(Path(env_font))
    candidates.extend(
        [
            ROOT / "fonts" / "NotoSansHebrew-Regular.ttf",
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/david.ttf"),
            Path("C:/Windows/Fonts/segoeui.ttf"),
        ]
    )
    for p in candidates:
        if p.exists():
            return p
    return None


def load_field_value_from_data_json(field_name: str) -> str | None:
    """קורא ערך שדה (fields.<field_name>.value) מתוך קובץ נתוני 161."""
    path_raw = os.getenv("MARK_DATA_JSON_PATH", str(DEFAULT_DATA_JSON))
    path = Path(path_raw)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    fields = payload.get("fields", {})
    if not isinstance(fields, dict):
        return None
    field_raw = fields.get(field_name, {})
    if not isinstance(field_raw, dict):
        return None
    value = field_raw.get("value")
    if value is None:
        return None
    value_str = str(value).strip()
    return value_str if value_str else None


def parse_args(argv: list[str]) -> tuple[str, Path, Path | None, Path | None]:
    args = argv[1:]
    if args and args[0] == "--info":
        input_path = Path(args[1]).resolve() if len(args) > 1 else DEFAULT_INPUT
        return "info", input_path, None, None

    fields_file = None
    positional: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--fields-file":
            if i + 1 >= len(args):
                raise SystemExit("--fields-file דורש נתיב אחריו")
            fields_file = Path(args[i + 1]).resolve()
            i += 2
            continue
        positional.append(args[i])
        i += 1

    input_path = Path(positional[0]).resolve() if positional else DEFAULT_INPUT
    output_path = (
        Path(positional[1]).resolve()
        if len(positional) > 1
        else input_path.with_name(f"{input_path.stem}-marked.pdf")
    )
    return "mark", input_path, output_path, fields_file


@dataclass
class DrawSpec:
    page_index: int
    text: str
    cx: float
    cy: float
    font_size: float
    char_space: float = 0.0
    digit_pitch: float | None = None
    color: tuple[float, float, float] = (0, 0, 0)
    fontname: str = "helv"
    fontfile: str | None = None
    test_dot: bool = False
    # אם מוגדר: הטקסט ממורכז בתוך רוחב קבוע סביב cx (מתאים לשדות שם בטופס)
    center_box_width: float | None = None


def measure_text_width(
    text: str,
    fontname: str,
    fontsize: float,
    measure_font: fitz.Font | None = None,
) -> float:
    if measure_font is not None:
        try:
            return float(measure_font.text_length(text, fontsize))
        except Exception:
            pass
    try:
        return float(fitz.get_text_length(text, fontname=fontname, fontsize=fontsize))
    except Exception:
        # fallback גס במקרה ששם פונט מותאם לא נתמך במדידה הישירה
        return max(1.0, len(text) * fontsize * 0.55)


def draw_spaced_text(
    page: fitz.Page,
    text: str,
    fontname: str,
    fontsize: float,
    cx: float,
    cy: float,
    char_space: float,
    digit_pitch: float | None,
    color: tuple[float, float, float] = (0, 0, 0),
    fontfile: str | None = None,
    measure_font: fitz.Font | None = None,
    center_box_width: float | None = None,
) -> None:
    chars = list(text)
    if not chars:
        return

    y_text = cy - (fontsize * 0.35)

    if center_box_width is not None and center_box_width > 0 and digit_pitch is None:
        half_w = center_box_width / 2.0
        half_h = max(fontsize * 0.7, fontsize * 1.15 / 2.0)
        rect = fitz.Rect(cx - half_w, cy - half_h, cx + half_w, cy + half_h)
        page.insert_textbox(
            rect,
            text,
            fontsize=fontsize,
            fontname=fontname,
            fontfile=fontfile,
            color=color,
            align=fitz.TEXT_ALIGN_CENTER,
            overlay=True,
        )
        return

    if digit_pitch is not None:
        n = len(chars)
        for i, ch in enumerate(chars):
            char_w = measure_text_width(ch, fontname=fontname, fontsize=fontsize, measure_font=measure_font)
            center_x = cx - ((n - 1) * digit_pitch) / 2 + i * digit_pitch
            x = center_x - char_w / 2
            page.insert_text(
                fitz.Point(x, y_text),
                ch,
                fontname=fontname,
                fontfile=fontfile,
                fontsize=fontsize,
                color=color,
                overlay=True,
            )
        return

    if char_space > 0:
        total = 0.0
        for i, ch in enumerate(chars):
            total += measure_text_width(ch, fontname, fontsize, measure_font=measure_font)
            if i < len(chars) - 1:
                total += char_space
        x = cx - total / 2
        for i, ch in enumerate(chars):
            page.insert_text(
                fitz.Point(x, y_text),
                ch,
                fontname=fontname,
                fontfile=fontfile,
                fontsize=fontsize,
                color=color,
                overlay=True,
            )
            x += measure_text_width(ch, fontname, fontsize, measure_font=measure_font)
            if i < len(chars) - 1:
                x += char_space
        return

    total = measure_text_width(text, fontname, fontsize, measure_font=measure_font)
    x = cx - total / 2
    page.insert_text(
        fitz.Point(x, y_text),
        text,
        fontname=fontname,
        fontfile=fontfile,
        fontsize=fontsize,
        color=color,
        overlay=True,
    )


class PdfMarker:
    """צובר פעולות כתיבה ושומר פעם אחת בסוף."""

    def __init__(self, input_pdf: Path):
        self.input_pdf = input_pdf
        self.doc = fitz.open(input_pdf)
        self.ops: list[DrawSpec] = []
        self.hebrew_font_path = resolve_hebrew_font_path()
        self._hebrew_font_alias = "hebrewfont0"
        self._hebrew_measure_font: fitz.Font | None = None
        if self.hebrew_font_path and self.hebrew_font_path.exists():
            try:
                self._hebrew_measure_font = fitz.Font(fontfile=str(self.hebrew_font_path))
            except Exception:
                self._hebrew_measure_font = None

    def add_number(
        self,
        value: str,
        x: float,
        y: float,
        *,
        page: int = 0,
        font_size: float = DEFAULT_FONT_SIZE,
        char_space: float = DEFAULT_MARK_CHAR_SPACE,
        digit_pitch: float | None = None,
        test_dot: bool = False,
    ) -> None:
        self.ops.append(
            DrawSpec(
                page_index=page,
                text=str(value),
                cx=float(x),
                cy=float(y),
                font_size=float(font_size),
                char_space=float(char_space),
                digit_pitch=digit_pitch if digit_pitch is None else float(digit_pitch),
                test_dot=test_dot,
                fontname="helv",
            )
        )

    def add_text(
        self,
        value: str,
        x: float,
        y: float,
        *,
        page: int = 0,
        font_size: float = DEFAULT_FONT_SIZE,
        char_space: float = 0.0,
        test_dot: bool = False,
        center_box_width: float | None = None,
    ) -> None:
        raw = str(value or "")
        normalized = normalize_hebrew_for_rendering(raw)
        self.ops.append(
            DrawSpec(
                page_index=page,
                text=normalized,
                cx=float(x),
                cy=float(y),
                font_size=float(font_size),
                char_space=float(char_space),
                digit_pitch=None,
                test_dot=test_dot,
                fontname=self._hebrew_font_alias if contains_hebrew(raw) else "helv",
                fontfile=str(self.hebrew_font_path) if contains_hebrew(raw) and self.hebrew_font_path else None,
                center_box_width=center_box_width,
            )
        )

    def apply(self) -> None:
        for op in self.ops:
            if op.page_index < 0 or op.page_index >= self.doc.page_count:
                raise RuntimeError(f"עמוד לא קיים: {op.page_index + 1}")
            page = self.doc[op.page_index]
            # המשתמש מזין קואורדינטות בפורמט PDF רגיל (0,0 בשמאל-למטה),
            # אבל PyMuPDF מצייר עם מקור בשמאל-למעלה, לכן ממירים כאן.
            cy_fitz = float(page.rect.height) - op.cy
            if op.fontfile:
                page.insert_font(fontname=op.fontname, fontfile=op.fontfile)
            if op.test_dot:
                page.draw_circle(
                    fitz.Point(op.cx, cy_fitz),
                    radius=2.2,
                    color=(1, 0, 0),
                    fill=(1, 0, 0),
                    overlay=True,
                )
            measure_font = self._hebrew_measure_font if op.fontfile else None
            draw_spaced_text(
                page=page,
                text=op.text,
                fontname=op.fontname,
                fontsize=op.font_size,
                cx=op.cx,
                cy=cy_fitz,
                char_space=op.char_space,
                digit_pitch=op.digit_pitch,
                color=op.color,
                fontfile=op.fontfile,
                measure_font=measure_font,
                center_box_width=op.center_box_width,
            )

    def save(self, output_pdf: Path) -> None:
        self.apply()
        self.doc.save(output_pdf)
        self.doc.close()


def build_default_specs(page_height: float) -> list[DrawSpec]:
    """תאימות לאחור: אותו מספר+שם כמו קודם."""
    cx = num_env("MARK_CX", DEFAULT_MARK_CX)
    cy = num_env("MARK_CY", DEFAULT_MARK_CY_FRAC * page_height)
    label = str_env("MARK_NUMBER", "024019507")
    font_size = num_env("MARK_FONT_SIZE", DEFAULT_FONT_SIZE)

    name_text = str_env("MARK_NAME", "שלמה בן משה")
    first_name = load_field_value_from_data_json("firstName") or "שלמה"
    name_char_space = num_env("MARK_NAME_CHAR_SPACE", DEFAULT_NAME_CHAR_SPACE)
    name_font_size = num_env("MARK_NAME_FONT_SIZE", font_size)
    name_cy = num_env("MARK_CY_NAME", cy + DEFAULT_NAME_CY_SHIFT)

    char_space = num_env("MARK_CHAR_SPACE", DEFAULT_MARK_CHAR_SPACE)
    digit_pitch = optional_positive_num_env("MARK_DIGIT_PITCH")
    if digit_pitch is None and DEFAULT_MARK_DIGIT_PITCH > 0:
        digit_pitch = DEFAULT_MARK_DIGIT_PITCH
    test_dot = os.getenv("MARK_TEST") == "1"
    name_center_box = optional_center_box_width("MARK_NAME_CENTER_BOX", DEFAULT_NAME_CENTER_BOX)

    return [
        DrawSpec(
            page_index=0,
            text=label,
            cx=487,
            cy=570,
            font_size=font_size,
            char_space=char_space,
            digit_pitch=digit_pitch,
            test_dot=test_dot,
        )
        ,
       DrawSpec(
            page_index=0,
            text=load_field_value_from_data_json("firstName") or "",
            cx=363.5,
            cy=580,
            font_size=name_font_size,
            char_space=name_char_space,
            digit_pitch=None,
            test_dot=test_dot,
            center_box_width=name_center_box,
       ),
       DrawSpec(
            page_index=0,
            text=load_field_value_from_data_json("lastName") or "",
            cx=200.5,
            cy=580,
            font_size=font_size,
            center_box_width=name_center_box,
        ),
        DrawSpec(
            page_index=0,
            text=((load_field_value_from_data_json("employeeBirthDate") or "").split("-")[2] if len((load_field_value_from_data_json("employeeBirthDate") or "").split("-")) >= 3 else (load_field_value_from_data_json("employeeBirthDate") or "")),
            cx=50,
            cy=572,
            font_size=10,
            char_space=0,
            digit_pitch=None,
            test_dot=test_dot,
        )
        ,
            DrawSpec(
            page_index=0,
            text=((load_field_value_from_data_json("employeeBirthDate") or "").split("-")[1] if len((load_field_value_from_data_json("employeeBirthDate") or "").split("-")) >= 3 else (load_field_value_from_data_json("employeeBirthDate") or "")),
            cx=65,
            cy=572,
            font_size=10,
            char_space=0,
            digit_pitch=None,
            test_dot=test_dot,
        )
        ,
            DrawSpec(
            page_index=0,
            text=((load_field_value_from_data_json("employeeBirthDate") or "").split("-")[0] if len((load_field_value_from_data_json("employeeBirthDate") or "").split("-")) >= 3 else (load_field_value_from_data_json("employeeBirthDate") or "")),
            cx=85,
            cy=572,
            font_size=10,
            char_space=0,
            digit_pitch=None,
            test_dot=test_dot,
        )
        ,     
    ]


def load_specs_from_json(json_path: Path) -> list[DrawSpec]:
    """
    פורמט:
    {
      "fields": [
        {"kind":"number","value":"024019507","x":396,"y":581,"page":0,"font_size":12,"char_space":4.4,"digit_pitch":0},
        {"kind":"text","value":"חגי זך","x":396,"y":561,"page":0,"font_size":12,"char_space":1,"center_box_width":120}
      ]
    }
    """
    if not json_path.exists():
        raise RuntimeError(f"fields-file לא נמצא: {json_path}")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    fields = payload.get("fields", [])
    if not isinstance(fields, list):
        raise RuntimeError("fields-file חייב לכלול מערך fields")

    specs: list[DrawSpec] = []
    for i, f in enumerate(fields, start=1):
        if not isinstance(f, dict):
            raise RuntimeError(f"fields[{i}] חייב להיות אובייקט")
        kind = str(f.get("kind", "text")).lower()
        value = str(f.get("value", ""))
        x = float(f["x"])
        y = float(f["y"])
        page = int(f.get("page", 0))
        font_size = float(f.get("font_size", DEFAULT_FONT_SIZE))
        char_space = float(f.get("char_space", 0))
        digit_pitch_raw = f.get("digit_pitch", None)
        digit_pitch = None if digit_pitch_raw in (None, 0, 0.0, "") else float(digit_pitch_raw)
        test_dot = bool(f.get("test_dot", False))

        if kind == "number":
            specs.append(
                DrawSpec(
                    page_index=page,
                    text=value,
                    cx=x,
                    cy=y,
                    font_size=font_size,
                    char_space=char_space if char_space else DEFAULT_MARK_CHAR_SPACE,
                    digit_pitch=digit_pitch,
                    test_dot=test_dot,
                )
            )
        elif kind == "text":
            box_raw = f.get("center_box_width", None)
            center_box: float | None
            if box_raw is None or box_raw == "":
                center_box = None
            else:
                bw = float(box_raw)
                center_box = None if bw <= 0 else bw
            specs.append(
                DrawSpec(
                    page_index=page,
                    text=value,
                    cx=x,
                    cy=y,
                    font_size=font_size,
                    char_space=char_space,
                    digit_pitch=None,
                    test_dot=test_dot,
                    center_box_width=center_box,
                )
            )
        else:
            raise RuntimeError(f"fields[{i}] kind לא נתמך: {kind}")
    return specs


def main() -> int:
    mode, input_path, output_path, fields_file = parse_args(sys.argv)

    if not input_path.exists():
        print(f"קובץ לא נמצא: {input_path}", file=sys.stderr)
        return 1

    doc = fitz.open(input_path)
    if doc.page_count == 0:
        print("אין עמודים בקובץ.", file=sys.stderr)
        return 1

    page0 = doc[0]
    width = float(page0.rect.width)
    height = float(page0.rect.height)
    rotation = int(page0.rotation)

    if mode == "info":
        print(f"קובץ: {input_path}")
        print(f"עמודים: {doc.page_count}")
        print(f"עמוד 1 — רוחב: {width} גובה: {height} סיבוב: {rotation}")
        doc.close()
        return 0

    if rotation != 0:
        print(f"אזהרה: סיבוב עמוד {rotation} — ייתכן שתידרש התאמת קואורדינטות.")
    doc.close()

    marker = PdfMarker(input_path)
    try:
        if fields_file is not None:
            specs = load_specs_from_json(fields_file)
        else:
            specs = build_default_specs(height)

        for spec in specs:
            if spec.digit_pitch is not None:
                marker.add_number(
                    value=spec.text,
                    x=spec.cx,
                    y=spec.cy,
                    page=spec.page_index,
                    font_size=spec.font_size,
                    char_space=spec.char_space,
                    digit_pitch=spec.digit_pitch,
                    test_dot=spec.test_dot,
                )
            else:
                marker.add_text(
                    value=spec.text,
                    x=spec.cx,
                    y=spec.cy,
                    page=spec.page_index,
                    font_size=spec.font_size,
                    char_space=spec.char_space,
                    test_dot=spec.test_dot,
                    center_box_width=spec.center_box_width,
                )

        assert output_path is not None
        marker.save(output_path)
    finally:
        if marker.doc is not None and not marker.doc.is_closed:
            marker.doc.close()

    print(f"נשמר: {output_path}")
    print(f"נרשמו {len(specs)} שדות.")
    if fields_file:
        print(f"מקור הגדרות: {fields_file}")
    else:
        print("מצב ברירת מחדל (תאימות לאחור).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
