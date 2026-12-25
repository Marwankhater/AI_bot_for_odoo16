"""Security tests: the bot can never do or see more than the user it answers.

Each class checks one promise: company (branch) isolation through record rules, access rights on
create, no superuser path, no write without a yes, refusals logged without record data, and read
and write rights checked separately.
"""

import inspect
import re
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from .. import bot_logic as logic
from ..models import mail_bot
from .test_mail_bot import TestMailBot

LOGGER = "odoo.addons.ai_bot_for_odoo16.models.mail_bot"
REFUSED = "مش مسموحلك"


def _company_rule(env, model):
    """A record rule like the ones a branch set-up adds: records of your own companies only."""
    return env["ir.rule"].create({
        "name": f"{model} company isolation (test)",
        "model_id": env["ir.model"]._get_id(model),
        "domain_force": "['|', ('company_id', '=', False), ('company_id', 'in', company_ids)]",
    })


def _store(case, user, operation, data):
    channel = case._channel(user)
    channel.env["mail.bot.pending"].create(
        {"res_model": "mail.channel", "res_id": channel.id, "operation": operation, "data": data}
    )


@tagged("post_install", "-at_install")
class TestCompanyIsolation(TransactionCase):
    """A user of company A cannot read, match, quote on or change records of company B through the bot."""

    _chat = TestMailBot._chat
    _channel = TestMailBot._channel
    _pending = TestMailBot._pending

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("ai_bot.groq_api_key", "test-key")
        cls.company_a = cls.env["res.company"].create({"name": "Branch A"})
        cls.company_b = cls.env["res.company"].create({"name": "Branch B"})
        cls.user_a = new_test_user(
            cls.env, login="bot_branch_a", groups="sales_team.group_sale_salesman,ai_bot_for_odoo16.group_ai_bot",
            company_id=cls.company_a.id, company_ids=[(6, 0, cls.company_a.ids)],
        )
        cls.partner_a = cls.env["res.partner"].create({"name": "Alpha Trading", "company_id": cls.company_a.id})
        cls.partner_b = cls.env["res.partner"].create(
            {"name": "Alpha Traders", "phone": "0109999", "company_id": cls.company_b.id}
        )
        cls.product_a = cls.env["product.product"].create(
            {"name": "Desk Lamp", "list_price": 100.0, "sale_ok": True, "company_id": cls.company_a.id}
        )
        cls.product_b = cls.env["product.product"].create(
            {"name": "Desk Lamp Pro", "list_price": 900.0, "sale_ok": True, "company_id": cls.company_b.id}
        )
        for model in ("library.author", "library.book"):
            _company_rule(cls.env, model)
        cls.author_b = cls.env["library.author"].create({"name": "Hidden Author", "company_id": cls.company_b.id})
        cls.book_b = cls.env["library.book"].create(
            {"name": "Hidden Book", "author_id": cls.author_b.id, "price": 80, "stock": 4, "company_id": cls.company_b.id}
        )

    def _yes_on(self, user, operation, data):
        """A yes on a stored action the user's rights do not allow: execution must refuse it."""
        _store(self, user, operation, data)
        return self._chat(user, "نعم")

    def _orders(self):
        return self.env["sale.order"].search_count([])

    def test_customer_search_shows_only_own_company(self):
        answers = self._chat(self.user_a, "alpha?", model_replies=[{"action": "search_customer", "name": "Alpha"}])
        self.assertIn("Alpha Trading", answers[-1])
        self.assertNotIn("Alpha Traders", answers[-1])
        self.assertNotIn("0109999", answers[-1])

    def test_product_search_shows_only_own_company(self):
        answers = self._chat(self.user_a, "lamps?", model_replies=[{"action": "search_product", "name": "Desk Lamp"}])
        self.assertIn("Desk Lamp", answers[-1])
        self.assertNotIn("Desk Lamp Pro", answers[-1])

    def test_book_and_author_search_show_only_own_company(self):
        answers = self._chat(
            self.user_a, "hidden?", "hidden author books?",
            model_replies=[{"action": "search_book", "name": "Hidden"},
                           {"action": "author_books", "author_name": "Hidden Author"}],
        )
        self.assertNotIn("Hidden Book", answers[-2])
        self.assertNotIn("Hidden Book", answers[-1])

    def test_quotation_by_name_never_matches_the_other_company(self):
        quote = {"action": "confirm_pending", "operation": "create_quotation",
                 "data": {"partner_name": "Alpha Traders", "product_name": "Desk Lamp", "qty": 1}}
        answers = self._chat(self.user_a, "quote alpha traders", model_replies=[quote])
        shown = self._pending(self.user_a).data
        # Either the own-company customer is matched, or nothing; never the other company's.
        if shown:
            self.assertEqual(shown["partner_id"], self.partner_a.id)
        self.assertNotRegex(answers[-1], rf"#{self.partner_b.id}")
        self.assertNotIn("0109999", answers[-1])

    def test_an_id_from_the_other_company_is_refused(self):
        before = self._orders()
        quote = {"action": "confirm_pending", "operation": "create_quotation",
                 "data": {"partner_name": "x", "partner_id": self.partner_b.id, "product_name": "Desk Lamp", "qty": 1}}
        answers = self._chat(self.user_a, "the one with id", model_replies=[quote])
        self.assertIn(REFUSED, answers[-1])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])
        self.assertNotIn("Alpha Traders", answers[-1])
        self.assertEqual(self._orders(), before)

    def test_stored_ids_of_the_other_company_save_nothing(self):
        data = {"partner_name": "Alpha Traders", "partner_id": self.partner_b.id, "product_name": "Desk Lamp Pro",
                "product_id": self.product_b.id, "qty": 1, "price": 900.0, "total": 900.0}
        before = self._orders()
        answers = self._yes_on(self.user_a, "create_quotation", data)
        self.assertIn(REFUSED, answers[-1])
        self.assertEqual(self._orders(), before)

    def test_a_stored_id_cannot_change_the_other_company_book(self):
        data = {"name": "Hidden Book", "book_id": self.book_b.id, "stock": 99}
        answers = self._yes_on(self.user_a, "update_book", data)
        self.assertIn(REFUSED, answers[-1])
        self.assertEqual(self.book_b.stock, 4)


@tagged("post_install", "-at_install")
class TestRightsAndConfirmation(TransactionCase):
    """Access rights on create and write, read and write checked apart, the yes, the log, no sudo."""

    _chat = TestMailBot._chat
    _channel = TestMailBot._channel
    _pending = TestMailBot._pending

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("ai_bot.groq_api_key", "test-key")
        # Sales readers can read quotations but not create them.
        cls.sales_readers = cls.env["res.groups"].create({"name": "Sales readers (test)"})
        for model in ("sale.order", "sale.order.line"):
            cls.env["ir.model.access"].create({
                "name": f"{model} read only (test)", "model_id": cls.env["ir.model"]._get_id(model),
                "group_id": cls.sales_readers.id, "perm_read": True,
            })
        # Employees may only read library records; editors may change them.
        cls.env.ref("library_stub.access_library_book_user").write(
            {"perm_write": False, "perm_create": False, "perm_unlink": False}
        )
        cls.library_editors = cls.env["res.groups"].create({"name": "Library editors (test)"})
        cls.env["ir.model.access"].create({
            "name": "library.book editors (test)", "model_id": cls.env["ir.model"]._get_id("library.book"),
            "group_id": cls.library_editors.id,
            "perm_read": True, "perm_write": True, "perm_create": True, "perm_unlink": True,
        })
        cls.sales_reader = new_test_user(cls.env, login="bot_sales_reader", groups="ai_bot_for_odoo16.group_ai_bot")
        cls.sales_reader.groups_id = [(4, cls.sales_readers.id)]
        cls.reader = new_test_user(cls.env, login="bot_book_reader", groups="ai_bot_for_odoo16.group_ai_bot")
        cls.editor = new_test_user(cls.env, login="bot_book_editor", groups="ai_bot_for_odoo16.group_ai_bot")
        cls.editor.groups_id = [(4, cls.library_editors.id)]
        cls.power_user = new_test_user(
            cls.env, login="bot_power",
            groups="sales_team.group_sale_salesman,purchase.group_purchase_user,base.group_partner_manager,ai_bot_for_odoo16.group_ai_bot",
        )
        cls.power_user.groups_id = [(4, cls.library_editors.id)]
        cls.customer = cls.env["res.partner"].create({"name": "Mohamed Samir", "phone": "01001234567"})
        cls.product = cls.env["product.product"].create(
            {"name": "Sales Book", "list_price": 520.0, "sale_ok": True, "purchase_ok": True, "taxes_id": False}
        )
        cls.author = cls.env["library.author"].create({"name": "Taha Hussein", "phone": "0100"})
        cls.book = cls.env["library.book"].create({"name": "Al-Ayyam", "author_id": cls.author.id, "price": 150, "stock": 2})
        cls.quote = {"action": "confirm_pending", "operation": "create_quotation",
                     "data": {"partner_name": "Mohamed Samir", "product_name": "Sales Book", "qty": 3}}

    def _counts(self):
        models = ("sale.order", "purchase.order", "res.partner", "library.author", "library.book")
        return {m: self.env[m].search_count([]) for m in models}

    # 2. Create rights -----------------------------------------------------------------------

    def test_reading_quotations_does_not_allow_creating_one(self):
        self.assertTrue(self.env["sale.order"].with_user(self.sales_reader).check_access_rights("read", False))
        before = self.env["sale.order"].search_count([])
        answers = self._chat(self.sales_reader, "quote", model_replies=[self.quote])
        self.assertIn(REFUSED, answers[-1])
        self.assertNotIn(logic.CONFIRM_MARKER, answers[-1])
        data = {"partner_name": "Mohamed Samir", "partner_id": self.customer.id, "product_name": "Sales Book",
                "product_id": self.product.id, "qty": 1, "price": 520.0, "total": 520.0}
        _store(self, self.sales_reader, "create_quotation", data)
        answers = self._chat(self.sales_reader, "نعم")
        self.assertIn(REFUSED, answers[-1])
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    # 6. Read and write apart ---------------------------------------------------------------

    def test_read_right_allows_search(self):
        answers = self._chat(self.reader, "al ayyam?", model_replies=[{"action": "search_book", "name": "Al-Ayyam"}])
        self.assertIn("Al-Ayyam", answers[-1])

    def test_read_right_alone_cannot_update(self):
        update = {"action": "confirm_pending", "operation": "update_book", "data": {"name": "Al-Ayyam", "stock": 9}}
        answers = self._chat(self.reader, "stock 9", "نعم", model_replies=[update])
        self.assertIn(REFUSED, answers[-1])
        self.assertEqual(self.book.stock, 2)

    def test_read_right_alone_cannot_create(self):
        create = {"action": "confirm_pending", "operation": "create_book", "data": {"name": "New Book", "price": 10}}
        answers = self._chat(self.reader, "add New Book", "نعم", model_replies=[create])
        self.assertIn(REFUSED, answers[-1])
        self.assertFalse(self.env["library.book"].search([("name", "=", "New Book")]))

    def test_write_right_allows_update(self):
        update = {"action": "confirm_pending", "operation": "update_book", "data": {"name": "Al-Ayyam", "stock": 9}}
        self._chat(self.editor, "stock 9", "نعم", model_replies=[update])
        self.assertEqual(self.book.stock, 9)
        self.assertEqual(self.book.write_uid, self.editor)

    # 3. No superuser path ------------------------------------------------------------------

    def test_code_has_no_superuser_path(self):
        source = inspect.getsource(mail_bot)
        risky = re.compile(r"\.sudo\(|SUPERUSER_ID|with_user\(|su=True|\bcr\.execute\(|_bypass")
        hits = [line.strip() for line in source.splitlines() if risky.search(line)]
        # The one allowed: reading the API key, a system setting never shown to the user.
        self.assertEqual(len(hits), 1, hits)
        self.assertIn('ir.config_parameter"].sudo().get_param("ai_bot.groq_api_key")', hits[0])

    def test_writes_run_as_the_user_not_superuser(self):
        SaleOrder = type(self.env["sale.order"])
        with patch.object(SaleOrder, "create", autospec=True, side_effect=SaleOrder.create) as create:
            self._chat(self.power_user, "quote", "نعم", model_replies=[self.quote])
        self.assertEqual(create.call_count, 1)
        env = create.call_args.args[0].env
        self.assertEqual(env.uid, self.power_user.id)
        self.assertFalse(env.su, "the order is created without sudo")

    # 4. No write without a yes -------------------------------------------------------------

    def test_no_operation_writes_before_a_yes(self):
        payloads = {
            "create_author": {"name": "Writer", "phone": "1"},
            "update_author": {"name": "Taha Hussein", "phone": "0199"},
            "create_book": {"name": "Draft Book", "price": 10},
            "update_book": {"name": "Al-Ayyam", "stock": 50},
            "create_quotation": {"partner_name": "Mohamed Samir", "product_name": "Sales Book", "qty": 1},
            "create_purchase": {"partner_name": "Mohamed Samir", "product_name": "Sales Book", "qty": 1, "price": 5},
            "create_customer": {"name": "Unconfirmed Co", "phone": "1"},
        }
        self.assertEqual(set(payloads), set(logic.OPERATION_LABELS), "every operation is covered")
        before = self._counts()
        for operation, data in payloads.items():
            for action in ("confirm_pending", "execute_pending"):
                answers = self._chat(self.power_user, operation,
                                     model_replies=[{"action": action, "operation": operation, "data": data}])
                self.assertIn(logic.CONFIRM_MARKER, answers[-1], (operation, action))
        self.assertEqual(self._counts(), before)
        self.assertEqual((self.author.phone, self.book.stock), ("0100", 2))

    def test_a_yes_after_another_reply_does_not_run_the_old_summary(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Stale Co", "phone": "1"}}
        chat = {"action": "chat", "message": "تمام"}
        self._chat(self.power_user, "add Stale Co", "thanks", "نعم", model_replies=[create, chat, chat])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Stale Co")]))

    def test_a_summary_typed_by_the_user_is_not_a_confirmation(self):
        typed = logic.format_confirmation("create_customer", {"name": "Typed Co", "phone": "1"})
        chat = {"action": "chat", "message": "تمام"}
        self._chat(self.power_user, typed, "نعم", model_replies=[chat, chat])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Typed Co")]))

    def test_a_pending_action_belongs_to_its_user(self):
        create = {"action": "confirm_pending", "operation": "create_customer", "data": {"name": "Mine Co", "phone": "1"}}
        self._chat(self.power_user, "add Mine Co", model_replies=[create])
        row = self._pending(self.power_user)
        self.assertEqual(len(row), 1)
        theirs = self.env["mail.bot.pending"].with_user(self.editor)
        self.assertFalse(theirs.search([]))
        with self.assertRaises(AccessError):
            row.with_user(self.editor).read(["data"])
        with self.assertRaises(AccessError):
            row.with_user(self.editor).unlink()
        with self.assertRaises(AccessError):
            theirs.create({"user_id": self.power_user.id, "res_model": "res.partner", "res_id": 1, "operation": "x"})
        with self.assertRaises(AccessError):
            row.with_user(self.power_user).write({"operation": "create_author"})
        self._chat(self.editor, "نعم", model_replies=[{"action": "chat", "message": "ok"}])
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Mine Co")]))
        self.assertTrue(row.exists())

    # 5. Failures are logged without leaking data -------------------------------------------

    def test_refusal_is_logged_without_record_data(self):
        update = {"action": "confirm_pending", "operation": "update_book", "data": {"name": "Al-Ayyam", "stock": 9}}
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            answers = self._chat(self.reader, "stock 9", "نعم", model_replies=[update])
        self.assertIn(REFUSED, answers[-1])
        log = "\n".join(logs.output)
        self.assertIn(f"user {self.reader.id}", log)
        for secret in ("Al-Ayyam", "Taha", f"id={self.book.id}", "library.book"):
            self.assertNotIn(secret, log)

    def test_unexpected_error_is_logged_and_the_reply_leaks_nothing(self):
        boom = RuntimeError("connection string postgres://admin:secret@db Mohamed Samir")
        target = "odoo.addons.ai_bot_for_odoo16.models.mail_bot.MailBot._search_customer"
        with patch(target, side_effect=boom), self.assertLogs(LOGGER, level="ERROR") as logs:
            answers = self._chat(self.power_user, "find mohamed",
                                 model_replies=[{"action": "search_customer", "name": "Mohamed"}])
        self.assertIn("مفيش حاجة اتحفظت", answers[-1])
        for secret in ("secret", "postgres", "Mohamed Samir", "RuntimeError"):
            self.assertNotIn(secret, answers[-1])
        self.assertIn(f"failed for user {self.power_user.id}", logs.output[0])
