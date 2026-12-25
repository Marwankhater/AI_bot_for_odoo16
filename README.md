<p align="center">
  <img src="docs/cover.png" alt="OdooBot AI" width="100%">
</p>

# OdooBot AI

[![tests](https://github.com/Marwankhater/AI_bot_for_odoo16/actions/workflows/tests.yml/badge.svg)](https://github.com/Marwankhater/AI_bot_for_odoo16/actions/workflows/tests.yml)

An Odoo 16 module that replaces the Discuss bot with a model that reads the conversation and does
the work in the ERP: it adds or changes authors and books, creates quotations and purchase orders,
and adds customers. Nothing is written until you confirm a summary of exactly what will be saved.

Case study: [a chat bot that writes in Odoo only after you confirm it](https://marwankhater.github.io/case-studies/odoo-bot/). Also on [AI systems on my site](https://marwankhater.github.io/#code).

## How it works

The module inherits `mail.bot`, so the bot stays where it already was, in Discuss.

- The last 14 messages go to the model (LLaMA 3.3 70B on Groq) with a system prompt that fixes the
  JSON action format, so a follow-up like "غير تليفونه" works without repeating the name.
- The reply is parsed and checked, never trusted. A missing required field is asked for instead of
  creating a half-empty record.
- Customers, products, authors and books are matched before the summary (`difflib`, 0.62), and the
  summary shows the record that was found with its id. Two close matches lead to a question.
- Prices and totals come from Odoo itself, computed on an unsaved order, so pricelist, taxes and
  fiscal position are real. If the total would differ at save time, nothing is saved and a fresh
  summary is shown.
- The action behind a summary is stored in Odoo (`mail.bot.pending`, one per user and chat, visible
  only to that user), and the summary is written from that stored data. A yes saves that data and
  nothing else, inside a savepoint, as the user who wrote the message and with that user's access
  rights. Text written by the model is never read back as an action. A yes works once, and only
  right after the summary. A record deleted between the summary and the yes is refused.
- When Groq rate-limits, the common flows are handled locally so the chat does not break.

One confirmed quotation, from the demo library module:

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

## What is sent to the provider

Each message that is not a yes or no to a summary sends this to Groq:

- the system prompt and the message itself, as typed;
- up to the last 14 comments of that chat (or of the record's chatter, when the bot is mentioned
  there), including other people's.

Phone numbers and emails are removed from the bot's own earlier replies before they are sent. Names,
record ids, products, quantities, prices and totals in those replies are sent. Messages written by
people are sent unchanged, including any phone number or email in them. The redaction is pattern
matching, not a guarantee: do not use the bot for data that must not leave your server.

## Setup

Odoo 16 Community with `mail`, `sale_management` and `purchase`.

1. Clone into your addons path:
   ```bash
   git clone https://github.com/Marwankhater/AI_bot_for_odoo16.git ai_bot_for_odoo16
   ```
2. Restart Odoo, update the apps list, install "OdooBot AI".
3. Settings > AI Bot (Groq) and paste a key from [console.groq.com](https://console.groq.com), or set
   `GROQ_API_KEY` in the server environment.
4. Settings > Users: tick **AI Bot (management)** for each person who should have it. Administrators
   have it already; everyone else keeps the standard OdooBot.
5. Message OdooBot in Discuss.

Without a key the bot behaves like the normal OdooBot.

## Tests

Two suites, both on every push (`.github/workflows/tests.yml`):

```bash
cd tests_unit && pytest        # 61 tests, no Odoo needed
```

The logic suite covers summaries, yes and no, required fields, totals and name matching. The Odoo
suite runs inside Odoo 16 with the model replaced by a stub, so it needs no key and no network: 49
tests, 20 of them in the security file. They check company isolation with foreign ids, write rights apart from
read rights, no superuser path, nothing written before a yes, and refusals logged without record data.
CI installs a minimal `library_stub` so the author and book paths run inside Odoo too.

## Limits

- The author and book actions expect `library.author` and `library.book`. Quotations, purchase
  orders, customers and product search work on a standard install.
- One provider (Groq) and one action format. A new action means a line in the system prompt, a
  handler mapping and a handler.
- The model only proposes. The module decides what is saved, and the user's own rights decide
  whether it can be.

License: LGPL-3, same as Odoo Community.
