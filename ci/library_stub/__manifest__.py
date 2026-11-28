# A minimal stand-in for the library module, used only by CI so the bot's book and author
# features can be tested inside Odoo. It is not part of the bot and is never installed with it.
{
    "name": "Library (test stand-in)",
    "version": "16.0.1.0.0",
    "depends": ["base"],
    "data": ["security/ir.model.access.csv"],
    "installable": True,
    "license": "LGPL-3",
}
