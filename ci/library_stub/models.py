from odoo import fields, models


class LibraryAuthor(models.Model):
    _name = "library.author"
    _description = "Author"

    name = fields.Char(required=True)
    phone = fields.Char()
    email = fields.Char()
    company_id = fields.Many2one("res.company")


class LibraryBook(models.Model):
    _name = "library.book"
    _description = "Book"

    name = fields.Char(required=True)
    author_id = fields.Many2one("library.author")
    price = fields.Float()
    stock = fields.Integer()
    rating = fields.Char()
    state = fields.Char()
    company_id = fields.Many2one("res.company")
