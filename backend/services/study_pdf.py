"""Keep the uploaded source page available alongside extracted questions."""

import io
import re
from itertools import groupby
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from services.study import fail


def page_count(data, mime):
    if mime != "application/pdf":
        return 1 if mime in {"image/png", "image/jpeg"} else 0
    import fitz

    with fitz.open(stream=data, filetype="pdf") as document:
        return document.page_count


def render_page(data, mime, page):
    if mime == "application/pdf":
        import fitz

        with fitz.open(stream=data, filetype="pdf") as document:
            if not 1 <= page <= document.page_count:
                fail("Source page not found", 404)
            source = document[page - 1]
            scale = min(2, 1500 / max(source.rect.width, source.rect.height, 1))
            return source.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
    if page != 1 or mime not in {"image/png", "image/jpeg"}:
        fail("Source page not found", 404)
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((1500, 1500))
        output = io.BytesIO()
        image.convert("RGB").save(output, "PNG")
        return output.getvalue()


def source_duration(text):
    hours = re.search(r"\btime\s*:?[ \t]*(\d{1,2})\s*(?:hours?|hrs?)\b", text or "", re.I)
    minutes = re.search(r"\btime\s*:?[ \t]*(\d{1,3})\s*(?:minutes?|mins?)\b", text or "", re.I)
    duration = 60 * int(hours[1]) if hours else int(minutes[1]) if minutes else None
    return duration if duration and 5 <= duration <= 300 else None


def pdf_text(text):
    fonts = Path(__file__).parents[1] / "data/fonts"
    for name, file in (("StudySans", "NotoSans-Regular.ttf"), ("StudyMath", "NotoSansMath-Regular.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / file)))
    normal = pdfmetrics.getFont("StudySans").face.charToGlyph
    math = pdfmetrics.getFont("StudyMath").face.charToGlyph

    def font(char):
        if char.isspace() or normal.get(ord(char)):
            return "StudySans"
        if math.get(ord(char)):
            return "StudyMath"
        fail(f"PDF export cannot render U+{ord(char):04X}. Edit the unsupported character in the question before exporting.")

    return "".join(
        f'<font name="{name}">{escape("".join(run))}</font>'
        for name, run in groupby(str(text), font)
    )
