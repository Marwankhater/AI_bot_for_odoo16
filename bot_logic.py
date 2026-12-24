"""Text handling for the bot, kept free of Odoo so it can be tested on its own.

The confirmation summary is the contract between the bot and the user: whatever is written in
it is exactly what gets saved when the user says yes. `clean_data` normalises an operation's data,
the module stores that, and `format_confirmation` writes the summary from it. A summary is never
read back from a message.

For orders the summary carries the id of the customer and product that were matched, so a yes
saves the order on exactly the records that were shown, and the totals Odoo computed for it.
Library changes work the same way: the author or book being changed, and the author a book is
linked to, are matched before the summary and saved by the id it shows.
"""

import json
import logging
import re
from difflib import SequenceMatcher

_logger = logging.getLogger(__name__)

CONFIRM_FOOTER = "تأكد وأكمل؟ (نعم / لا)"
CONFIRM_MARKER = "تأكد وأكمل؟"

OPERATION_LABELS = {
    "create_author": "➕ إضافة مؤلف جديد",
    "update_author": "✏️ تعديل بيانات مؤلف",
    "create_book": "➕ إضافة كتاب جديد",
    "update_book": "✏️ تعديل بيانات كتاب",
    "create_quotation": "➕ إنشاء عرض سعر",
    "create_purchase": "➕ إنشاء أمر شراء",
    "create_customer": "➕ إضافة عميل جديد",
}

FIELD_LABELS = {
    "name": "👤 الاسم",
    "book_id": "🔖 رقم الكتاب",
    "new_name": "👤 الاسم الجديد",
    "phone": "📞 التليفون",
    "email": "📧 الإيميل",
    "author_name": "👤 المؤلف",
    "author_id": "🔖 رقم المؤلف",
    "partner_name": "👤 العميل",
    "partner_id": "🔖 رقم العميل",
    "product_name": "📦 المنتج",
    "product_id": "🔖 رقم المنتج",
    "qty": "🔢 الكمية",
    "price": "💰 السعر",
    "untaxed": "🧾 قبل الضريبة",
    "total": "🧮 الإجمالي شامل الضريبة",
    "stock": "📦 المخزون",
    "state": "🔄 الحالة",
    "rating": "⭐ التقييم",
}
NUMERIC_FIELDS = {"qty", "price", "untaxed", "total", "stock"}
MONEY_FIELDS = {"price", "untaxed", "total"}
ID_FIELDS = {"partner_id", "product_id", "author_id", "book_id"}
# Stands for a phone or email left out of the history sent to the model.
HIDDEN = "[محذوف]"
EMAIL = re.compile(r"[^\s|<>@]+@[^\s|<>@]+\.\w+")
LABELLED_PHONE = re.compile(r"(📞(?: التليفون:)?)[ \t]*[^|\n]+")
# Six digits or more, not part of a reference (S00023), a record id (#14) or an amount (1234567.00).
LONG_NUMBER = re.compile(r"(?<![\w#.])\+?\d(?:[ ()-]?\d){5,}(?!\w|\.\d)")
# Worked out by the system for the summary, never taken from the model.
COMPUTED_FIELDS = {"untaxed", "total"}

APPROVE_WORDS = {
    "نعم", "ايوه", "أيوه", "اه", "أه", "ok", "okay", "yes", "تمام", "تم", "يلا",
    "ماشي", "موافق", "وافقت", "اوكي", "أوكي", "اكيد", "أكيد", "نفذ", "نفذه",
    "كمل", "كمّل", "كمله", "كمّله", "اعمل", "اشتغل",
}
REJECT_WORDS = {"لا", "إلغاء", "الغاء", "cancel", "no", "وقف", "بلاش"}

STATES = {"draft", "available", "out_of_stock"}
RATINGS = {"no_rating", "poor", "fair", "good", "very_good", "excellent"}


# Normalising -------------------------------------------------------------------------------

def normalize_digits(text):
    return (text or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def normalize_arabic(text):
    text = normalize_digits((text or "").lower())
    for old, new in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        text = text.replace(old, new)
    return " ".join(text.split())


FILLER_WORDS = ("كتاب", "كتب", "الكتاب", "الكتب", "منتج", "المنتج", "قطعه", "قطع", "عدد", "اسم", "عميل", "العميل")


def simplify_for_lookup(text):
    """Lower-case, one spelling per letter, and without words like "كتاب" that are not part of a name."""
    text = normalize_arabic(text)
    for token in FILLER_WORDS:
        text = re.sub(r"(?<!\S)%s(?!\S)" % re.escape(token), " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def name_score(lookup, candidate) -> float:
    """How well a typed name matches a record name, from 0 to 1."""
    lookup, candidate = simplify_for_lookup(lookup), simplify_for_lookup(candidate)
    if not lookup or not candidate:
        return 0.0
    if candidate == lookup:
        return 1.0
    if candidate in lookup or lookup in candidate:
        shorter, longer = sorted((len(candidate), len(lookup)))
        return 0.9 + (shorter / max(longer, 1)) * 0.09
    return SequenceMatcher(None, lookup, candidate).ratio()


MATCH_THRESHOLD = 0.62
AMBIGUITY_MARGIN = 0.05


def rank_matches(lookup, candidates, key=lambda c: c, threshold=MATCH_THRESHOLD):
    """[(score, candidate)] for the candidates whose name scores at least `threshold`, best first."""
    scored = ((name_score(lookup, key(c) or ""), c) for c in candidates)
    return sorted((pair for pair in scored if pair[0] >= threshold), key=lambda pair: -pair[0])


def pick_match(ranked, margin=AMBIGUITY_MARGIN) -> tuple[object, list]:
    """(match, close_ones) from `rank_matches` output.

    One exact name wins. Otherwise the best one wins only if nothing else is within `margin`
    of it; if several are, there is no match and the close ones are returned so the user can
    be asked which one they mean. Nothing above the threshold gives (None, []).
    """
    if not ranked:
        return None, []
    exact = [c for score, c in ranked if score >= 1.0]
    if exact:
        return (exact[0], []) if len(exact) == 1 else (None, exact)
    best = ranked[0][0]
    close = [c for score, c in ranked if best - score <= margin]
    return (close[0], []) if len(close) == 1 else (None, close)


def extract_quantity(text):
    matches = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)", normalize_digits(text or ""))
    if not matches:
        return None
    value = float(matches[-1])
    return int(value) if value.is_integer() else value


# Replies from the model ----------------------------------------------------------------------

def parse_model_json(raw_text) -> dict | None:
    """The JSON object in a model reply, tolerating code fences and text around it. None if absent."""
    if not raw_text:
        return None
    text = re.sub(r"```(?:json)?", "", raw_text).strip().rstrip("`").strip()
    for candidate in (text, *(m.group(0) for m in [re.search(r"\{.*\}", text, re.DOTALL)] if m)):
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError) as error:
            _logger.debug("not valid JSON, trying next candidate: %s", error)
            continue
        if isinstance(value, dict):
            return value
    return None


def is_approval(text):
    return (text or "").strip().lower() in APPROVE_WORDS


def is_rejection(text):
    return (text or "").strip().lower() in REJECT_WORDS


# Required data -------------------------------------------------------------------------------

def _positive(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def missing_fields(operation, data) -> list[str]:
    data = data or {}
    missing = []
    if operation in ("create_quotation", "create_purchase"):
        if not data.get("partner_name"):
            missing.append("اسم العميل" if operation == "create_quotation" else "اسم المورد")
        if not data.get("product_name"):
            missing.append("اسم المنتج")
        if not _positive(data.get("qty")):
            missing.append("الكمية")
        if operation == "create_purchase" and not _positive(data.get("price")):
            missing.append("السعر")
    elif operation in ("create_author", "create_customer"):
        if not data.get("name"):
            missing.append("الاسم")
        if not data.get("phone") and not data.get("email"):
            missing.append("رقم التليفون أو الإيميل")
    elif operation == "update_author":
        if not data.get("name"):
            missing.append("اسم المؤلف")
        if not any(data.get(f) for f in ("new_name", "phone", "email")):
            missing.append("بيانات التعديل")
    elif operation == "create_book":
        if not data.get("name"):
            missing.append("اسم الكتاب")
        if not any(data.get(f) for f in ("author_name", "price", "stock")):
            missing.append("المؤلف أو السعر أو المخزون")
    elif operation == "update_book":
        if not data.get("name"):
            missing.append("اسم الكتاب")
        if not any(data.get(f) for f in ("new_name", "price", "stock", "state", "rating", "author_name")):
            missing.append("بيانات التعديل")
        if data.get("state") and data["state"] not in STATES:
            missing.append("حالة صحيحة (%s)" % "، ".join(sorted(STATES)))
        if data.get("rating") and data["rating"] not in RATINGS:
            missing.append("تقييم صحيح (%s)" % "، ".join(sorted(RATINGS)))
    else:
        missing.append("نوع العملية")
    return missing


MISSING_HINTS = {
    "create_author": "ابعت الاسم ومعاه رقم التليفون أو الإيميل قبل ما أسيف المؤلف.",
    "create_customer": "ابعت الاسم ومعاه رقم التليفون أو الإيميل قبل ما أسيف العميل.",
    "create_book": "ابعت اسم الكتاب ومعاه حاجة واحدة على الأقل: المؤلف أو السعر أو المخزون.",
    "update_author": "قولّي اسم المؤلف وكمان التعديل المطلوب إيه.",
    "update_book": "قولّي اسم الكتاب وكمان إيه البيانات اللي عايز تعدلها.",
    "create_quotation": "محتاج اسم العميل واسم المنتج والكمية، والسعر بجيبه من المنتج أو الكتاب.",
    "create_purchase": "محتاج اسم المورد واسم المنتج والكمية والسعر قبل ما أعمل أمر الشراء.",
}


def missing_data_message(operation, data):
    missing = missing_fields(operation, data)
    if not missing:
        return None
    return "لسه محتاج: %s\n%s" % ("، ".join(missing), MISSING_HINTS.get(operation, "كمّل البيانات الناقصة الأول."))


# What leaves Odoo ----------------------------------------------------------------------------

def redact(text):
    """Remove phone numbers and emails from a bot reply before it goes back to the model."""
    text = LABELLED_PHONE.sub(r"\1 " + HIDDEN, EMAIL.sub(HIDDEN, text))
    return LONG_NUMBER.sub(HIDDEN, text)


# The confirmation summary --------------------------------------------------------------------

def format_money(value):
    """Two decimals, unless that would hide part of the amount (a currency with three, say)."""
    value = float(value)
    return f"{value:.2f}" if abs(value - round(value, 2)) < 1e-9 else repr(value)


def _format_value(key, value):
    if key in ID_FIELDS:
        return f"#{int(value)}"
    if key in MONEY_FIELDS:
        return format_money(value)
    # One field per line: a value with a line break in it could pass for another field.
    return " ".join(str(value).splitlines())


def clean_data(data) -> dict[str, object]:
    """Only known fields with a value: numbers as numbers, text on one line."""
    clean = {}
    for key in FIELD_LABELS:
        value = (data or {}).get(key)
        if value in (None, "", 0) or HIDDEN in str(value):
            continue
        if key in NUMERIC_FIELDS | ID_FIELDS:
            # "1,200" is 1200. A comma left after that is not guessed at: the field is asked for again.
            digits = re.sub(r"(?<=\d)[,٬](?=\d{3}(?!\d))", "", normalize_digits(str(value)))
            number = None if re.search(r"\d[,٬]\d", digits) else re.search(r"[-+]?\d+(?:\.\d+)?", digits)
            if not number:
                continue
            raw = number.group(0)
            value = float(raw) if "." in raw else int(raw)
        else:
            value = " ".join(str(value).splitlines()).strip()
        if value not in ("", 0):
            clean[key] = value
    return clean


def format_confirmation(operation, data, extra_lines=(), details=None) -> str:
    """The summary shown before any write. Only known fields with a value are listed.

    `details` maps a field to text shown after its value (a phone number next to a customer id,
    a currency after a total). It helps the user recognise the record and is not stored.
    """
    details = details or {}
    lines = ["تأكيد العملية 🔍", OPERATION_LABELS[operation], ""]
    for key, label in FIELD_LABELS.items():
        value = (data or {}).get(key)
        if value not in (None, "", 0):
            extra = " ".join(str(details.get(key) or "").split())
            lines.append(f"{label}: {_format_value(key, value)}" + (f" {extra}" if extra else ""))
    lines.extend(extra_lines)
    lines += ["", CONFIRM_FOOTER]
    return "\n".join(lines)
