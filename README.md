<p align="center">
  <img src="docs/cover.png" alt="OdooBot AI" width="100%">
</p>

# OdooBot AI

An Odoo 16 module that swaps the default OdooBot in Discuss for an LLM (LLaMA 3.3 70B on Groq).
You message it the way you'd message a coworker, and it creates or updates records for you:
authors, books, quotations, purchase orders and customers.

<div align="center">

![Odoo](https://img.shields.io/badge/Odoo-16.0-purple?style=for-the-badge&logo=odoo)
![Python](https://img.shields.io/badge/Python-3.10+-blue?style=for-the-badge&logo=python)
![LLaMA](https://img.shields.io/badge/LLaMA-3.3--70B-green?style=for-the-badge)
![Groq](https://img.shields.io/badge/Groq-Free%20Tier-orange?style=for-the-badge)
![License](https://img.shields.io/badge/License-LGPL--3-brightgreen?style=for-the-badge)

</div>

<!-- TODO: add a short demo gif (docs/demo.gif) -->

## Why I built it

The built-in OdooBot is basically a scripted FAQ. It can't understand a normal sentence and it
can't do anything inside the system. I wanted to see how far you get if a model reads the
conversation, works out what the user wants, and hands a structured action to the Odoo ORM,
with a confirmation step so nothing gets written by accident.

## How it works

```mermaid
flowchart LR
    A["User message<br/>in Discuss"] --> B["mail.bot override"]
    B --> C["Groq · LLaMA 3.3 70B<br/>+ last 14 messages"]
    C --> D["JSON action"]
    D -- search --> S["Read with the<br/>user's rights"] --> I
    D -- write --> E{"Required fields<br/>present?"}
    E -- no --> F["Bot asks for<br/>what's missing"] --> A
    E -- yes --> M{"One customer and<br/>product match?"}
    M -- "several close" --> Q["Bot asks which one"] --> A
    M -- yes --> G["Summary with the record ids<br/>and Odoo's totals"]
    G -- "user: نعم" --> H["Saved exactly as shown,<br/>as the user, in a savepoint"]
    H --> I["Reply in chat"]
```

The parts that took the most work:

- The last 14 messages go to the model as context, so a follow-up like "غير تليفونه" works without repeating the name.
- The model has to answer in JSON. The module parses it, checks the required fields and asks for anything missing instead of creating half-empty records.
- The model never writes anything. Every create or update is shown as a summary first. When the user answers yes, the module reads the data back from that summary and saves exactly that, so what was confirmed is what gets saved.
- For quotations and purchase orders the customer and product are looked up before the summary is built. The summary shows the record that was found, with its real name, its id and a phone or reference, and the yes saves the order on that id. If two records match about equally well (two "Mohamed ..." customers, say), the bot asks which one instead of guessing.
- Library changes work the same way: the author or book being changed, and the author a new book is linked to, are matched before the summary, shown with their id, and saved on that id. A record deleted between the summary and the yes is refused, and nothing is saved.
- The price, the amount before tax and the total with tax in the summary are computed by Odoo itself (pricelist, product taxes, fiscal position) on an unsaved order. If the total would come out different at save time, nothing is saved and a fresh summary is shown.
- Everything runs as the user who wrote the message, with their own access rights. Someone who cannot create a quotation in the Sales app cannot create one by asking the bot.
- Name lookup is fuzzy (`difflib`, threshold 0.62), so "مروان" still finds "Marwan Ashraf".
- Quotation prices come from the customer's pricelist (or the book's price), so nobody has to type them.
- If Groq rate-limits the request, the common flows (like building a quotation) are handled locally so the chat doesn't just break.
- Arabic, English or a mix of both, typos included. Replies are formatted right-to-left.

## Example conversations

### Adding an author
```
Mitchell Admin:   ضيفلي مؤلف اسمه سامر سمير رقمه 055889
OdooBot:          تأكيد العملية 🔍
                  ➕ إضافة مؤلف جديد
                  👤 الاسم: سامر سمير
                  📞 التليفون: 055889
                  تأكد وأكمل؟ (نعم / لا)

Mitchell Admin:   نعم
OdooBot:          تمام! المؤلف اتضاف ✅
                  👤 سامر سمير
                  📞 055889
                  📧 —
```

### Creating a quotation with auto-pricing
```
Mitchell Admin:   عايز اعمل عرض سعر
OdooBot:          أي منتج؟

Mitchell Admin:   كتاب المبيعات
OdooBot:          كام كمية؟

Mitchell Admin:   3 كتب
OdooBot:          لسه محتاج: اسم العميل

Mitchell Admin:   العميل محمد
OdooBot:          لقيت أكتر من عميل قريب من "محمد"، تقصد مين؟
                  • محمد سمير (#14) | 📞 01001234567
                  • محمد سعيد (#15) | 📧 m.saeed@example.com
                  ابعتلي الاسم كامل أو الرقم.

Mitchell Admin:   محمد سمير
OdooBot:          تأكيد العملية 🔍
                  ➕ إنشاء عرض سعر
                  👤 العميل: محمد سمير
                  🔖 رقم العميل: #14 | 📞 01001234567
                  📦 المنتج: كتاب المبيعات
                  🔖 رقم المنتج: #7
                  🔢 الكمية: 3
                  💰 السعر: 520.00
                  🧾 قبل الضريبة: 1560.00
                  🧮 الإجمالي شامل الضريبة: 1778.40 LE
                  تأكد وأكمل؟ (نعم / لا)

Mitchell Admin:   نعم
OdooBot:          تمام! عرض السعر اتعمل ✅
                  🧾 S00023
                  👤 محمد سمير
                  📦 كتاب المبيعات
                  🔢 الكمية: 3
                  💰 سعر الوحدة: 520.00
                  🧾 قبل الضريبة: 1560.00
                  🧮 الإجمالي شامل الضريبة: 1778.40 LE
```

The total in the summary is the total of the saved quotation, tax included (14% here).

### Updating a record
```
Mitchell Admin:   change samer's phone to 01099999999
OdooBot:          تأكيد العملية 🔍
                  ✏️ تعديل بيانات مؤلف
                  👤 الاسم: samer
                  📞 التليفون: 01099999999
                  تأكد وأكمل؟ (نعم / لا)

Mitchell Admin:   نعم
OdooBot:          تم التعديل ✅
                  👤 samer
                  📞 01099999999
                  📧 samer124@gmail.com
```

## What it can do

| Feature | Status |
|---------|--------|
| Add / update / search authors | ✅ |
| Add / update / search books | ✅ |
| Create quotations (auto-price from book) | ✅ |
| Create purchase orders | ✅ |
| Add / search customers | ✅ |
| Search products with stock & price | ✅ |
| Confirmation before every write, saved exactly as shown | ✅ |
| Orders saved on the customer and product shown, at the total shown | ✅ |
| Asks which one when two customers or products are close | ✅ |
| Runs with the user's own access rights | ✅ |
| Fuzzy Arabic/English name matching | ✅ |
| Full conversation memory (14 messages) | ✅ |
| Rate limit fallback (local handling) | ✅ |
| RTL formatted chat responses | ✅ |

## Tech details

| | |
|---|---|
| ERP | Odoo 16 Community |
| Model | LLaMA 3.3 70B |
| Inference | Groq Cloud |
| Hook | `mail.bot` inheritance |
| Context | last 14 messages |
| Name matching | `difflib.SequenceMatcher` (score ≥ 0.62) |
| Writes | Odoo ORM as the current user, inside a savepoint |
| Tests | 59 logic tests and 44 Odoo integration tests (19 of them on security), run on every push |
| Config | Settings > AI Bot (Groq), or `GROQ_API_KEY` |

The module only inherits `mail.bot`. No core files are touched, so uninstalling it leaves nothing behind.

## Adding another module

Supporting a new model means adding three things. First the action in the system prompt:

```python
{"action": "create_employee", "name": "", "job_title": "", "department": ""}
```

Then the handler mapping:

```python
handlers = {
    ...
    'create_employee': self._exec_create_employee,
}
```

And the handler itself:

```python
def _exec_create_employee(self, data):
    employee = self.env['hr.employee'].create({
        'name': data.get('name'),
        'job_title': data.get('job_title') or '',
    })
    return f"✅ Employee added: {employee.name}"
```

The model picks the new action up from the prompt, there's nothing to retrain.

## Requirements

- Odoo 16 Community with `mail`, `sale_management` and `purchase`
- A Groq API key (the free tier is enough for testing and internal use)
- The author and book actions expect `library.author` and `library.book` from a library module, which is what I used for the demo. Quotations, purchase orders, customers and product search work on a standard Odoo install. Stock levels show in product search when the Inventory app is installed.

## Setup

1. Get a key from [console.groq.com](https://console.groq.com).
2. Clone the module into your addons path:
   ```bash
   git clone https://github.com/Marwankhater/AI_bot_for_odoo16.git ai_bot_for_odoo16
   ```
3. Restart Odoo, update the apps list, search for "OdooBot AI" and install it.
4. Go to Settings > General Settings > AI Bot (Groq) and paste the key. Setting `GROQ_API_KEY` in the server environment works too.
5. Open Discuss and message OdooBot.

Without a key the bot behaves like the normal OdooBot.

## Tests

```bash
# The text logic: summaries, yes and no, required fields, name matching. No Odoo needed.
cd tests_unit && pytest

# Inside Odoo 16, with the model replaced by a stub, so no key or network is needed.
odoo-bin -d test_db -i ai_bot_for_odoo16 --test-tags /ai_bot_for_odoo16 --stop-after-init
```

The Odoo tests check the things that matter most: nothing is created before a yes, a "no" cancels,
a model reply asking to execute still produces a summary, names are saved as typed, two similar
customers lead to a question, a confirmed quotation goes to the customer id that was shown, the
total in the summary equals the saved order total, users without Sales or Contacts rights are refused,
and books and authors are saved on the record the summary showed. CI installs a minimal stand-in for
the library module (`ci/library_stub`) so the book and author paths run inside Odoo too. Both suites
run on every push (`.github/workflows/tests.yml`).

`tests/test_security.py` checks that the bot never does or sees more than the user it answers:

- A user of company A cannot find, quote on or change company B's customers, products, books or
  authors, even with B's record ids in a forged summary (record rules, `ir.rule`).
- A user who can read quotations but has no create right cannot create one (`ir.model.access`).
- Read and write rights are checked apart: read-only users can search books but not add or change them.
- No superuser path: the only `sudo()` in the bot reads the API key, and orders are created as the user.
- Every operation shows a summary and saves nothing until the user's own yes to the latest summary.
- Refusals and failures are logged with the user id only; no record data in the log or the chat reply.

## Why Groq and LLaMA

Every reply can end up as a database write, so the model has to stick to the JSON format. LLaMA 3.3 70B
is reliable at that and handles Arabic well, and Groq is fast enough that the chat doesn't feel laggy.

## Roadmap

- Voice input
- Reports through chat
- Scheduled reminders
- HR, Inventory and Accounting actions

## License

LGPL-3, same as Odoo Community.

---

Made by [Marwan Khater](https://www.linkedin.com/in/marwan-khater-811660219/) · [GitHub](https://github.com/Marwankhater)
