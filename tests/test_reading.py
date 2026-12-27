"""How the AI's answer is turned into values. Nothing unclear may get through."""
import httpx
import pytest

from app import checks, gemini, pdf, reading

from .helpers import HARBOR, IRONBRIDGE, KEYS, ai_answer, expected_fields, pdf_bytes


def read(monkeypatch, name, answer):
    monkeypatch.setattr(gemini, "read_invoice", lambda images: answer)
    pages, is_scan = pdf.open_invoice(pdf_bytes(name))
    return reading.read(pdf_bytes(name), [p["image"] for p in pages], is_scan)


def test_only_page_images_reach_the_ai(monkeypatch):
    sent = {}
    monkeypatch.setattr(gemini, "_ask", lambda name, content, schema: sent.update(content=content) or ai_answer(HARBOR))
    pages, is_scan = pdf.open_invoice(pdf_bytes(HARBOR))
    reading.read(pdf_bytes(HARBOR), [p["image"] for p in pages], is_scan)
    text = " ".join(part["text"] for part in sent["content"] if part["type"] == "text")
    assert text == gemini.READING_PROMPT + " Page 1:"
    assert "HP-20418" not in text and "harbor" not in text.lower()


@pytest.mark.parametrize("name", KEYS)
def test_scans_are_recognised(name):
    assert pdf.open_invoice(pdf_bytes(name))[1] == (name == IRONBRIDGE)


def test_positions_come_from_the_pdf_itself(monkeypatch):
    number = read(monkeypatch, HARBOR, ai_answer(HARBOR))["fields"]["invoice_number"]
    top, left, bottom, right = number["box"]  # the fake AI said 100-120, 100-200
    assert number["confirmed"] and 170 < top < bottom < 200 and 800 < left < right < 920


def test_a_value_not_in_the_pdf_text_is_left_blank(monkeypatch):
    number = read(monkeypatch, HARBOR, ai_answer(HARBOR, invoice_number="HP-20419"))["fields"]["invoice_number"]
    assert number["value"] is None and "isn't in the PDF" in number["note"]


def test_a_wrongly_converted_amount_uses_the_printed_one_only_if_confirmed(monkeypatch):
    answer = ai_answer(HARBOR)
    answer["total"]["value"] = "116.64"
    assert read(monkeypatch, HARBOR, answer)["fields"]["total"]["value"] == "1166.40"
    answer = ai_answer(IRONBRIDGE)
    answer["total"]["value"] = "51.84"  # nothing can confirm a scan, so this stays blank
    assert read(monkeypatch, IRONBRIDGE, answer)["fields"]["total"]["value"] is None


@pytest.mark.parametrize("printed, value, accepted", [
    ("12/01/2026", "2026-12-01", True), ("12/01/2026", "2026-01-12", False), ("13/12/2026", "2026-12-13", True),
    ("14 December 2026", "2026-12-14", True), ("14 December 2026", "2026-12-15", False), ("2026-12-09", "2026-12-09", True),
    ("Dec 3, 2026", "2026-12-03", True), ("soon", "soon", False)])
def test_dates(printed, value, accepted):
    item = reading._clean("invoice_date", {"value": value, "printed_text": printed}, 1)
    assert (item["value"] == value) == accepted and (accepted or item["note"])


@pytest.mark.parametrize("text, number", [("$1,080.00", "1080.00"), ("8%", "8"), ("Tax at 8%", "8"), ("20 cases", "20"),
                                          ("1.080,00", None), ("12 or 13", None), ("-5", None), ("($40.00)", None), ("(8%)", "8"), ("", None), ("1,08", None)])
def test_numbers(text, number):
    found = reading.number(text)
    assert (None if found is None else str(found)) == number


def test_missing_values_are_reported_not_guessed(monkeypatch):
    found = read(monkeypatch, HARBOR, ai_answer(HARBOR, invoice_number=None, invoice_date=None))
    result = checks.check_reading(checks.Invoice(found), 1, False)
    assert result.status == checks.REVIEW and "invoice number and invoice date" in result.finding and result.owner and result.question


# --- When Gemini fails

def gemini_says(monkeypatch, *replies):
    replies, calls = list(replies), []

    def post(*args, **kwargs):
        calls.append(kwargs)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply[0], json=reply[1])
    monkeypatch.setattr(gemini.httpx, "post", post)
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    return calls


GOOD = (200, {"choices": [{"finish_reason": "stop", "message": {"content": "{\"ok\": true}"}}]})


@pytest.mark.parametrize("replies, message", [
    ([(429, {}), (429, {})], "free usage limit"), ([(503, {}), (503, {})], "overloaded"), ([(401, {})], "refused"), ([(404, {})], "refused"),
    ([httpx.ReadTimeout("x"), httpx.ReadTimeout("x")], "in time"), ([httpx.ConnectError("x"), httpx.ConnectError("x")], "reach"),
    ([(200, {"choices": []})], "incomplete"),
    ([(200, {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]})], "incomplete")])
def test_every_failure_is_an_error(monkeypatch, replies, message):
    gemini_says(monkeypatch, *replies)
    with pytest.raises(gemini.AIProblem, match=message):
        gemini.read_invoice([b"page"])


def test_one_automatic_second_try(monkeypatch):
    calls = gemini_says(monkeypatch, (503, {}), GOOD)
    assert gemini.read_invoice([b"page"]) == {"ok": True} and len(calls) == 2


def test_prices_are_withheld_when_asking_about_wording(monkeypatch):
    asked = {}
    monkeypatch.setattr(gemini, "_ask", lambda name, content, schema: asked.update(text=content[0]["text"]) or {
        "matches": [{"invoice_line": 1, "purchase_order_line": 1, "reason": "Same"}, {"invoice_line": 2, "purchase_order_line": 9, "reason": "Invented"}]})
    assert gemini.match_wording({1: "Task chair", 2: "Desk"}, {1: "Office chair"}) == {1: (1, "Same")}
    assert "$" not in asked["text"] and "150" not in asked["text"]


@pytest.mark.parametrize("failure", [(429, {}), (503, {}), httpx.ReadTimeout("x")])
def test_the_backup_model_takes_over_and_is_named(monkeypatch, failure):
    calls = gemini_says(monkeypatch, failure, GOOD)
    assert gemini.read_invoice([b"page"]) == {"ok": True}
    assert [c["json"]["model"] for c in calls] == [gemini.MODEL, gemini.BACKUP_MODEL]
    assert gemini.model_used() == "Gemini 3.1 Flash-Lite"
    gemini_says(monkeypatch, GOOD)
    gemini.read_invoice([b"page"])
    assert gemini.model_used() == "Gemini 3.5 Flash-Lite"


@pytest.mark.parametrize("wrong", ["2026-01-12", "12/01/2026"])
def test_a_date_read_day_first_is_corrected_only_when_the_pdf_confirms_it(monkeypatch, wrong):
    """Seen live: Gemini sometimes reads 12/01/2026 as 12 January."""
    answer = ai_answer(HARBOR)
    answer["invoice_date"].update(value=wrong, printed_text="12/01/2026")
    found = read(monkeypatch, HARBOR, answer)["fields"]["invoice_date"]
    assert found["value"] == "2026-12-01" and found["note"] == "Read as month/day/year"
    answer = ai_answer(IRONBRIDGE)
    answer["invoice_date"].update(value=wrong, printed_text="12/01/2026")
    assert read(monkeypatch, IRONBRIDGE, answer)["fields"]["invoice_date"]["value"] is None


def test_spaces_and_dashes_in_long_numbers_are_not_a_misreading():
    clean = lambda key, value, printed: reading._clean(key, {"value": value, "printed_text": printed}, 1)["value"]
    assert clean("bank_account_number", "1185530947", "1185-5309-47") == "1185530947"
    assert clean("vendor_phone", "5555550127", "(555) 555-0127") == "5555550127"
    assert clean("bank_account_number", "1185530948", "1185-5309-47") is None
