"""A payment takes as long as the cart says, first for the first try and then for the second."""

import time

from database import connect


def charge(customer_id, total_cents, card_token):
    with connect() as database:
        database.execute("UPDATE carts SET tries = tries + 1 WHERE id = %s", (card_token,))
        cart = database.execute("SELECT * FROM carts WHERE id = %s", (card_token,)).fetchone()
    seconds = [float(part) for part in cart.payments.split(",")]
    time.sleep(seconds[min(cart.tries, len(seconds)) - 1])
    return True
