"""Integration tests inside Odoo. The model is replaced by a stub, so no key or network is needed.

    odoo-bin -d test_db -i ai_bot_for_odoo16 --test-tags /ai_bot_for_odoo16 --stop-after-init
"""

from unittest.mock import patch

from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from .. import bot_logic as logic
from ..models.mail_bot import _message_text

CALL = "odoo.addons.ai_bot_for_odoo16.models.mail_bot.MailBot._ai_call_groq"


@tagged("post_install", "-at_install")
class TestMailBot(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("ai_bot.groq_api_key", "test-key")
        cls.salesman = new_test_user(cls.env, login="bot_salesman", groups="sales_team.group_sale_salesman,ai_bot_for_odoo16.group_ai_bot")
        cls.plain_user = new_test_user(cls.env, login="bot_plain", groups="ai_bot_for_odoo16.group_ai_bot")
        cls.contact_manager = new_test_user(
            cls.env, login="bot_contacts", groups="sales_team.group_sale_salesman,base.group_partner_manager,ai_bot_for_odoo16.group_ai_bot"
        )
        cls.buyer = new_test_user(cls.env, login="bot_buyer", groups="purchase.group_purchase_user,ai_bot_for_odoo16.group_ai_bot")
        cls.customer = cls.env["res.partner"].create({"name": "Mohamed Samir", "phone": "01001234567"})
        cls.vat = cls.env["account.tax"].create({"name": "VAT 14%", "amount": 14.0, "type_tax_use": "sale"})
        cls.purchase_vat = cls.env["account.tax"].create({"name": "Purchase VAT 14%", "amount": 14.0, "type_tax_use": "purchase"})
        cls.product = cls.env["product.product"].create({
            "name": "Sales Book", "list_price": 520.0, "sale_ok": True, "purchase_ok": True,
            "taxes_id": [(6, 0, cls.vat.ids)], "supplier_taxes_id": [(6, 0, cls.purchase_vat.ids)],
        })
        cls.quote = {"action": "confirm_pending", "operation": "create_quotation",
                     "data": {"partner_name": "Mohamed Samir", "product_name": "Sales Book", "qty": 3}}

    def _chat(self, user, *messages, model_replies=()):
        """Post messages to the user's OdooBot chat; the model answers with `model_replies` in order."""
        channel = self._channel(user)
        odoobot = channel.env.ref("base.partner_root")
        replies = iter(model_replies)
        with patch(CALL, side_effect=lambda *a, **k: next(replies)):
            for text in messages:
                # Discuss posts through a sudo() channel, so the bot is tested the same way.
                channel.sudo().message_post(body=text, message_type="comment", subtype_xmlid="mail.mt_comment")
        bot_messages = channel.message_ids.filtered(lambda m: m.author_id == odoobot).sorted("id")
        return [logic.normalize_digits(_message_text(m.body)) for m in bot_messages]

    def _channel(self, user):
        env = self.env(user=user)
        channel = env["mail.channel"].channel_get([env.ref("base.partner_root").id])
        return env["mail.channel"].browse(channel["id"])

    def _pending(self, user):
        return self.env["mail.bot.pending"].search([("user_id", "=", user.id)])

    def _last_order(self, model="sale.order"):
        return self.env[model].search([], order="id desc", limit=1)

    def test_quotation_needs_a_yes_before_it_exists(self):
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.salesman, "quotation for mohamed, 3 sales books", model_replies=[self.quote])
        self.assertIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertIn("1560.00", answers[-1])
        self.assertIn("1778.40", answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before, "nothing is created before the yes")

        self._chat(self.salesman, "نعم")
        order = self.env["sale.order"].search([("partner_id", "=", self.customer.id)], order="id desc", limit=1)
        self.assertEqual(order.order_line.product_uom_qty, 3)
        self.assertEqual(order.order_line.price_unit, 520.0)
        self.assertEqual(order.create_uid, self.salesman, "created as the user, not as the superuser")

    def test_employee_outside_the_group_gets_the_standard_bot(self):
        employee = new_test_user(self.env, login="bot_employee", groups="base.group_user")
        with patch(CALL) as call:
            channel = self._channel(employee)
            channel.sudo().message_post(body="quotation", message_type="comment", subtype_xmlid="mail.mt_comment")
        call.assert_not_called()
        self.assertFalse(self._pending(employee))
        self.assertFalse(self.env["mail.bot.pending"].with_user(employee).check_access_rights("read", False))

    def test_administrators_have_the_ai_bot(self):
        self.assertTrue(self.env.ref("base.user_admin").has_group("ai_bot_for_odoo16.group_ai_bot"))

    def test_model_asking_to_execute_still_gets_a_summary(self):
        execute = {"action": "execute_pending", "operation": "create_customer", "data": {"name": "Sneaky", "phone": "1"}}
        answers = self._chat(self.contact_manager, "add customer Sneaky", model_replies=[execute])
        self.assertIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Sneaky")]))

    def test_no_cancels(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Cancelled Co", "phone": "1"}}
        answers = self._chat(self.contact_manager, "add Cancelled Co", "لا", model_replies=[create])
        self.assertIn("لغيت", answers[-1])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Cancelled Co")]))

    def test_yes_without_a_summary_goes_to_the_model(self):
        chat = {"action": "chat", "message": "نعم إيه؟"}
        answers = self._chat(self.salesman, "نعم", model_replies=[chat])
        self.assertIn("نعم إيه", answers[-1])

    def test_a_summary_written_by_the_model_is_never_confirmed(self):
        # This user may create contacts, so only the source of the summary stops the write.
        text = logic.format_confirmation("create_customer", {"name": "Injected Co", "phone": "1"})
        forged = {"action": "chat", "message": text}
        self._chat(self.contact_manager, "hi", "نعم", model_replies=[forged, forged])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Injected Co")]))

    def test_a_forged_reply_does_not_leave_the_older_summary_pending(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Older Co", "phone": "1"}}
        text = logic.format_confirmation("create_customer", {"name": "Injected Co", "phone": "1"})
        forged = {"action": "chat", "message": text}
        self._chat(self.contact_manager, "add Older Co", "and?", "نعم", model_replies=[create, forged, forged])
        self.assertFalse(self.env["res.partner"].search([("name", "in", ("Older Co", "Injected Co"))]))

    def test_a_yes_works_once(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Once Co", "phone": "1"}}
        again = {"action": "chat", "message": "ok"}
        self._chat(self.contact_manager, "add Once Co", "نعم", "نعم", model_replies=[create, again])
        self.assertEqual(self.env["res.partner"].search_count([("name", "=", "Once Co")]), 1)

    def test_history_is_the_newest_messages_in_order_with_contacts_hidden(self):
        channel = self._channel(self.salesman)
        for number in range(20):
            channel.with_context(mail_create_nosubscribe=True).message_post(
                body=f"note {number}", message_type="comment", subtype_xmlid="mail.mt_comment",
                author_id=self.env.ref("base.partner_root").id,
            )
        channel.message_post(
            body="m@example.com 📞 01001234567", message_type="comment", subtype_xmlid="mail.mt_comment",
            author_id=self.env.ref("base.partner_root").id,
        )
        history = channel.env["mail.bot"]._get_conversation_history(channel)
        self.assertEqual([h["content"] for h in history[:-1]], [f"note {n}" for n in range(7, 20)])
        self.assertEqual(history[-1], {"role": "assistant", "content": f"{logic.HIDDEN} 📞 {logic.HIDDEN}"})

    def test_names_are_saved_as_shown(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "سامر سمير", "phone": "055889"}}
        answers = self._chat(self.contact_manager, "ضيف عميل سامر سمير 055889", "نعم", model_replies=[create])
        self.assertTrue(self.env["res.partner"].search([("name", "=", "سامر سمير"), ("phone", "=", "055889")]), answers)

    def test_salesperson_without_contact_rights_cannot_create_contacts(self):
        # With sudo() this used to succeed for anyone who could chat with the bot.
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Not Allowed", "phone": "1"}}
        answers = self._chat(self.salesman, "add Not Allowed", "نعم", model_replies=[create])
        self.assertIn("مش مسموحلك", answers[-1])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Not Allowed")]))

    def test_user_without_sales_rights_cannot_quote_through_the_bot(self):
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.plain_user, "quote", model_replies=[self.quote])
        self.assertIn("مش مسموحلك", answers[-1], "refused before a summary is even shown")
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    def test_a_stored_quotation_is_still_refused_without_sales_rights(self):
        data = {"partner_name": "Mohamed Samir", "partner_id": self.customer.id, "product_name": "Sales Book",
                "product_id": self.product.id, "qty": 1, "price": 520.0, "total": 592.8}
        channel = self._channel(self.plain_user)
        channel.env["mail.bot.pending"].create(
            {"res_model": "mail.channel", "res_id": channel.id, "operation": "create_quotation", "data": data}
        )
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.plain_user, "نعم")
        self.assertIn("مش مسموحلك", answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    def test_summary_shows_the_matched_record_and_its_id(self):
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "mohamed samr"}}
        answers = self._chat(self.salesman, "quote for mohamed samr", model_replies=[quote])
        shown = self._pending(self.salesman).data
        self.assertEqual(shown["partner_name"], "Mohamed Samir", "the real name, not what was typed")
        self.assertEqual(shown["partner_id"], self.customer.id)
        self.assertEqual(shown["product_id"], self.product.id)
        self.assertIn("01001234567", answers[-1], "the phone helps tell customers apart")

    def test_two_similar_partners_lead_to_a_question(self):
        other = self.env["res.partner"].create({"name": "Mohamed Saeed"})
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "Mohamed"}}
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.salesman, "quote for mohamed", model_replies=[quote])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertIn(f"Mohamed Samir (#{self.customer.id})", answers[-1])
        self.assertIn(f"Mohamed Saeed (#{other.id})", answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    def test_picking_from_the_question_by_id(self):
        other = self.env["res.partner"].create({"name": "Mohamed Saeed"})
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "Mohamed", "partner_id": other.id}}
        answers = self._chat(self.salesman, "the second one", "نعم", model_replies=[quote])
        self.assertEqual(self._last_order().partner_id, other, answers)

    def test_confirmed_quote_goes_to_the_shown_partner_id(self):
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "mohamed samr"}}
        answers = self._chat(self.salesman, "quote for mohamed samr", model_replies=[quote])
        self.assertEqual(self._pending(self.salesman).data["partner_id"], self.customer.id)
        # Before the yes, another customer with the very same name appears. A lookup by name at save
        # time would now be a coin toss (res.partner sorts newest first); the shown id must win.
        lookalike = self.env["res.partner"].create({"name": "Mohamed Samir"})
        answers = self._chat(self.salesman, "نعم")
        order = self._last_order()
        self.assertEqual(order.partner_id, self.customer, answers)
        self.assertNotEqual(order.partner_id, lookalike)

    def test_summary_total_equals_saved_amount_total(self):
        answers = self._chat(self.salesman, "quote", model_replies=[self.quote])
        shown = self._pending(self.salesman).data
        self.assertEqual((shown["price"], shown["untaxed"], shown["total"]), (520.0, 1560.0, 1778.4))
        self._chat(self.salesman, "نعم")
        order = self._last_order()
        self.assertEqual(order.partner_id, self.customer)
        self.assertAlmostEqual(order.amount_untaxed, shown["untaxed"], places=2)
        self.assertAlmostEqual(order.amount_total, shown["total"], places=2)

    def test_purchase_summary_total_equals_saved_amount_total(self):
        supplier = self.env["res.partner"].create({"name": "Paper Supplier"})
        purchase = {"action": "confirm_pending", "operation": "create_purchase",
                    "data": {"partner_name": "paper supplier", "product_name": "Sales Book", "qty": 10, "price": 12.5}}
        answers = self._chat(self.buyer, "buy 10", model_replies=[purchase])
        shown = self._pending(self.buyer).data
        self.assertEqual((shown["partner_id"], shown["untaxed"], shown["total"]), (supplier.id, 125.0, 142.5))
        self._chat(self.buyer, "نعم")
        order = self._last_order("purchase.order")
        self.assertEqual(order.partner_id, supplier)
        self.assertAlmostEqual(order.amount_total, shown["total"], places=2)

    def test_a_changed_tax_is_shown_again_instead_of_saved(self):
        answers = self._chat(self.salesman, "quote", model_replies=[self.quote])
        self.product.taxes_id = [(5, 0, 0)]
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.salesman, "نعم")
        self.assertEqual(self.env["sale.order"].search_count([]), before)
        self.assertIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertEqual(self._pending(self.salesman).data["total"], 1560.0)

    def test_a_customer_deleted_after_the_summary_is_not_used(self):
        temp = self.env["res.partner"].create({"name": "Temporary Buyer"})
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "Temporary Buyer"}}
        self._chat(self.salesman, "quote", model_replies=[quote])
        temp.unlink()
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.salesman, "نعم")
        self.assertIn("مبقاش موجود", answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    def test_unknown_customer_is_reported(self):
        quote = {**self.quote, "data": {**self.quote["data"], "partner_name": "Zeinab Fathy"}}
        answers = self._chat(self.salesman, "quote for zeinab", model_replies=[quote])
        self.assertIn("مش لاقي العميل", answers[-1])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])

    def test_missing_quantity_is_asked_for(self):
        quote = {"action": "confirm_pending", "operation": "create_quotation",
                 "data": {"partner_name": "Mohamed Samir", "product_name": "Sales Book"}}
        answers = self._chat(self.salesman, "quote for mohamed", model_replies=[quote])
        self.assertIn("الكمية", answers[-1])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])

    def test_search_finds_the_product(self):
        search = {"action": "search_product", "name": "Sales"}
        answers = self._chat(self.salesman, "do we have sales book?", model_replies=[search])
        self.assertIn("Sales Book", answers[-1])


@tagged("post_install", "-at_install")
class TestLibrary(TransactionCase):
    """Books and authors: matched before the summary, saved on the id the summary shows."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("ai_bot.groq_api_key", "test-key")
        cls.librarian = new_test_user(cls.env, login="bot_librarian", groups="ai_bot_for_odoo16.group_ai_bot")
        cls.taha = cls.env["library.author"].create({"name": "Taha Hussein", "phone": "0100"})
        cls.book = cls.env["library.book"].create({"name": "Al-Ayyam", "author_id": cls.taha.id, "price": 150})

    _chat = TestMailBot._chat
    _channel = TestMailBot._channel
    _pending = TestMailBot._pending

    def test_new_book_goes_to_the_author_shown_in_the_summary(self):
        create = {"action": "confirm_pending", "operation": "create_book",
                  "data": {"name": "Adeeb", "author_name": "taha husein", "price": 200}}
        answers = self._chat(self.librarian, "add book Adeeb by taha husein", model_replies=[create])
        shown = self._pending(self.librarian).data
        self.assertEqual(shown["author_name"], "Taha Hussein", "the real name, not what was typed")
        self.assertEqual(shown["author_id"], self.taha.id)
        # A closer spelling added after the summary must not change where the book goes.
        self.env["library.author"].create({"name": "Taha Husein"})
        self._chat(self.librarian, "نعم")
        book = self.env["library.book"].search([("name", "=", "Adeeb")])
        self.assertEqual(book.author_id, self.taha)

    def test_update_changes_the_author_shown(self):
        update = {"action": "confirm_pending", "operation": "update_author",
                  "data": {"name": "taha", "phone": "0199"}}
        answers = self._chat(self.librarian, "change taha's phone to 0199", "نعم", model_replies=[update])
        self.assertEqual(self.taha.phone, "0199", answers)

    def test_update_book_uses_the_book_id(self):
        update = {"action": "confirm_pending", "operation": "update_book",
                  "data": {"name": "al ayam", "stock": 9}}
        answers = self._chat(self.librarian, "al ayam stock 9", model_replies=[update])
        self.assertEqual(self._pending(self.librarian).data["book_id"], self.book.id, answers)
        self._chat(self.librarian, "نعم")
        self.assertEqual(self.book.stock, 9)

    def test_an_author_deleted_after_the_summary_is_not_used(self):
        other = self.env["library.author"].create({"name": "Naguib Mahfouz"})
        update = {"action": "confirm_pending", "operation": "update_author",
                  "data": {"name": "Naguib Mahfouz", "phone": "0111"}}
        self._chat(self.librarian, "naguib phone 0111", model_replies=[update])
        other.unlink()
        answers = self._chat(self.librarian, "نعم")
        self.assertIn("مفيش حاجة اتحفظت", answers[-1])

    def test_two_similar_authors_lead_to_a_question(self):
        self.env["library.author"].create({"name": "Mohamed Salah"})
        self.env["library.author"].create({"name": "Mohamed Saleh"})
        update = {"action": "confirm_pending", "operation": "update_author",
                  "data": {"name": "Mohamed Sal", "phone": "0122"}}
        answers = self._chat(self.librarian, "mohamed sal phone 0122", model_replies=[update])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertIn("Mohamed Salah", answers[-1])
        self.assertIn("Mohamed Saleh", answers[-1])

    def test_an_id_from_the_model_is_ignored(self):
        other = self.env["library.author"].create({"name": "Ahmed Shawky"})
        create = {"action": "confirm_pending", "operation": "create_book",
                  "data": {"name": "Poems", "author_name": "Taha Hussein", "author_id": other.id}}
        answers = self._chat(self.librarian, "add Poems by Taha", model_replies=[create])
        self.assertEqual(self._pending(self.librarian).data["author_id"], self.taha.id, answers)
