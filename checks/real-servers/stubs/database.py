"""SQLite in the place of the shop's real database."""

import sqlite3
from collections import namedtuple
from types import SimpleNamespace

FILE = "/tmp/shop.db"


def row(cursor, values):
    return namedtuple("Row", [column[0] for column in cursor.description])(*values)


class connect:
    def __enter__(self):
        self.connection = sqlite3.connect(FILE, timeout=5)
        self.connection.row_factory = row
        return self

    def __exit__(self, error, *_):
        self.connection.rollback() if error else self.connection.commit()
        self.connection.close()

    def execute(self, query, values=()):
        return self.connection.execute(query.replace("%s", "?"), values)

    def cart(self, cart_id):
        cart = self.execute("SELECT * FROM carts WHERE id = %s", (cart_id,)).fetchone()
        items = [SimpleNamespace(sku=f"MUG-{n}", quantity=1, price_cents=900) for n in range(cart.items)]
        return SimpleNamespace(
            id=cart.id, customer_id=1, total_cents=900 * cart.items, card_token=cart.id, items=items
        )
