"""Turns an uploaded PDF into page images, and finds where a value is printed."""
import io
import re
import threading

import pypdfium2 as pdfium

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 10
LONGEST_SIDE = 1700  # pixels; clear enough to read, small enough for free hosting
_lock = threading.Lock()  # the PDF library handles one document at a time


class UploadProblem(Exception):
    """The file can't be used. The message is shown to the person who uploaded it."""


def _jpeg(image, quality=82):
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def open_invoice(data):
    """Check the file and return (pages, is_scan). Each page has an image and its size."""
    if not data:
        raise UploadProblem("That file is empty. Please choose the invoice PDF again.")
    if len(data) > MAX_BYTES:
        raise UploadProblem("That file is larger than 5 MB. Please upload a smaller PDF.")
    if b"%PDF-" not in data[:1024]:
        raise UploadProblem("That file isn't a PDF. Please upload the invoice as a PDF.")
    with _lock:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as e:
            if "password" in str(e).lower():
                raise UploadProblem("That PDF is locked with a password. Please upload an unlocked copy.")
            raise UploadProblem("That PDF is damaged and can't be opened. Please ask for a new copy.")
        try:
            if not 1 <= len(doc) <= MAX_PAGES:
                raise UploadProblem(f"Please upload a PDF with 1 to {MAX_PAGES} pages. This one has {len(doc)}.")
            pages, is_scan = [], False
            for page in doc:
                image = page.render(scale=LONGEST_SIDE / max(page.get_size())).to_pil()
                pages.append({"width": image.width, "height": image.height, "image": _jpeg(image)})
                is_scan = is_scan or _looks_scanned(page)
            return pages, is_scan
        except pdfium.PdfiumError:
            raise UploadProblem("That PDF is damaged and can't be opened. Please ask for a new copy.")
        finally:
            doc.close()


def _looks_scanned(page):
    """A page with almost no text, or one that is mostly a single picture."""
    if len(page.get_textpage().get_text_range().strip()) < 20:
        return True
    width, height = page.get_size()
    for item in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = item.get_bounds()
        if (right - left) * (top - bottom) > 0.7 * width * height:
            return True
    return False


def _squash(text):
    return re.sub(r"\s+", "", text)


def locate(data, values):
    """For PDFs with real text: confirm each value is printed and pin down exactly where.

    Each value has printed, page and box. Adds confirmed (True or False) and improves box when possible.
    """
    with _lock:
        doc = pdfium.PdfDocument(data)
        try:
            texts, squashed = {}, {}
            for n in range(len(doc)):
                texts[n + 1] = doc[n].get_textpage()
                squashed[n + 1] = _squash(texts[n + 1].get_text_range())
            for value in values:
                printed, number = value.get("printed"), value.get("page")
                on = [n for n, text in squashed.items() if printed and _squash(printed) in text]
                value["confirmed"] = bool(on)
                if on and number not in on:  # right value, wrong page
                    number, value["page"], value["box"] = on[0], on[0], None
                if value["confirmed"]:
                    value["box"] = _exact_box(doc[number - 1], texts[number], printed, value.get("box")) or value.get("box")
        finally:
            doc.close()


def _exact_box(page, text, printed, near):
    if page.get_rotation():
        return None
    x0, y0, x1, y1 = page.get_cropbox()
    width, height = x1 - x0, y1 - y0
    found, search = [], text.search(printed.strip(), match_case=True)
    while (hit := search.get_next()) is not None:
        rects = [text.get_rect(i) for i in range(text.count_rects(*hit))]
        if rects:
            left, bottom = min(r[0] for r in rects), min(r[1] for r in rects)
            right, top = max(r[2] for r in rects), max(r[3] for r in rects)
            found.append([round(1000 * (y1 - top) / height), round(1000 * (left - x0) / width),
                          round(1000 * (y1 - bottom) / height), round(1000 * (right - x0) / width)])
    if not found:
        return None
    if not near:
        return found[0] if len(found) == 1 else None
    middle = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    ny, nx = middle(near)
    return min(found, key=lambda b: (middle(b)[0] - ny) ** 2 + (middle(b)[1] - nx) ** 2)


def close_up(data, page_number, box):
    """An enlarged picture of one value and its surroundings."""
    with _lock:
        doc = pdfium.PdfDocument(data)
        try:
            page = doc[page_number - 1]
            image = page.render(scale=min(4, 3400 / max(page.get_size()))).to_pil()
        finally:
            doc.close()
    top, left, bottom, right = (v / 1000 for v in box)
    # Generous margins: positions read from a scan can be slightly off
    tall, wide = max(bottom - top, 0.012), max(right - left, 0.06)
    area = (max(left - wide * 2.8, 0), max(top - tall * 1.1, 0), min(right + wide * 0.8, 1), min(bottom + tall * 1.1, 1))
    return _jpeg(image.crop((int(area[0] * image.width), int(area[1] * image.height),
                             int(area[2] * image.width), int(area[3] * image.height))), 90)
