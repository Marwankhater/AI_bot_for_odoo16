from odoo import fields, models


class MailBotPending(models.Model):
    """The write a user was shown a summary of and has not answered yet: one per user and thread."""

    _name = "mail.bot.pending"
    _description = "AI bot action waiting for a yes"

    user_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user, ondelete="cascade")
    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    operation = fields.Char(required=True)
    data = fields.Json()

    _sql_constraints = [
        ("thread_uniq", "unique(user_id, res_model, res_id)", "Only one pending action per user and thread."),
    ]
