"""What is stored for a yes and what is hidden from the model. No Odoo needed: `pytest tests_unit`."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("bot_logic", Path(__file__).parents[1] / "bot_logic.py")
logic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(logic)


def test_clean_data_keeps_known_fields_typed_and_on_one_line():
    raw = {"name": "a\nb", "qty": "٥ units", "price": "99.5", "stock": 0, "total": "n/a", "evil": "x",
           "phone": logic.HIDDEN, "email": ""}
    assert logic.clean_data(raw) == {"name": "a b", "qty": 5, "price": 99.5}
    assert logic.clean_data({"price": "1,200", "qty": "12,5"}) == {"price": 1200}


@pytest.mark.parametrize("text,hidden", [
    ("📞 التليفون: 055889", f"📞 التليفون: {logic.HIDDEN}"),
    ("• Ali | a.b@example.com | +20 100 123 4567", f"• Ali | {logic.HIDDEN} | {logic.HIDDEN}"),
    ("🔖 رقم العميل: #14 | 📞 0100", f"🔖 رقم العميل: #14 | 📞 {logic.HIDDEN}"),
    ("call ٠١٠٠١٢٣٤٥٦٧.", f"call {logic.HIDDEN}."),
])
def test_redact_hides_phones_and_emails(text, hidden):
    assert logic.redact(text) == hidden


@pytest.mark.parametrize("text", ["🧾 S00023", "#1234567", "🧮 1234567.00 LE", "💰 12.345678", "🔢 الكمية: 3"])
def test_redact_keeps_references_ids_and_amounts(text):
    assert logic.redact(text) == text
