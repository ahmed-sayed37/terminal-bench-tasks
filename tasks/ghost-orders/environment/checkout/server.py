"""The checkout service. app1, app2 and app3 run this same file."""

import logging

from flask import Flask, Response, render_template, request, stream_with_context

import payments
import receipts
from database import connect
from photos import read_photo

app = Flask(__name__)
log = logging.getLogger("checkout")


@app.post("/checkout")
def checkout():
    cart = load_cart(request.cookies["cart"])

    # The customer can press the button again, so show the order that is there already.
    order = newest_order(cart.id)
    if order is not None:
        log.info("cart=%s was ordered before status=200", cart.id)
        return confirmation(order), 200

    if not payments.charge(cart.customer_id, cart.total_cents, cart.card_token):
        log.warning("cart=%s payment declined status=402", cart.id)
        return render_template("declined.html"), 402

    order = save_order(cart)
    try:
        receipts.send(order)
    except receipts.ReceiptError:
        log.error("cart=%s order=%s receipt failed status=500", cart.id, order)
        return render_template("error.html"), 500

    log.info("cart=%s order=%s status=201", cart.id, order)
    return confirmation(order), 201


def confirmation(order):
    """The page has photos of the items and of three other products, then the order number.

    The photos are inside the page and they are big, so send it in pieces and let the
    customer see the first ones while the others are still on the way.
    """

    def pieces():
        yield render_template("confirmation_top.html")
        for item in order_items(order):
            yield render_template("confirmation_item.html", item=item, photo=read_photo(item.sku))
        for product in other_products():
            yield render_template("confirmation_idea.html", photo=read_photo(product.sku))
        yield render_template("confirmation_bottom.html", order=order)

    return Response(stream_with_context(pieces()), mimetype="text/html")


def newest_order(cart_id):
    with connect() as database:
        row = database.execute(
            "SELECT id FROM orders WHERE cart_id = %s ORDER BY id DESC LIMIT 1", (cart_id,)
        ).fetchone()
    return row and row.id


def save_order(cart):
    """The database fills in the order number, and created_at from its own clock."""
    with connect() as database:
        order = database.execute(
            "INSERT INTO orders (customer_id, cart_id, channel, total_cents, status)"
            " VALUES (%s, %s, 'web', %s, 'paid') RETURNING id",
            (cart.customer_id, cart.id, cart.total_cents),
        ).fetchone().id
        for item in cart.items:
            database.execute(
                "INSERT INTO order_items (order_id, sku, quantity, price_cents)"
                " VALUES (%s, %s, %s, %s)",
                (order, item.sku, item.quantity, item.price_cents),
            )
    return order


def load_cart(cart_id):
    with connect() as database:
        return database.cart(cart_id)


def order_items(order_id):
    with connect() as database:
        return database.execute(
            "SELECT sku, quantity, price_cents FROM order_items WHERE order_id = %s", (order_id,)
        ).fetchall()


def other_products():
    """Three random products, to give the customer an idea for the next order."""
    with connect() as database:
        return database.execute("SELECT sku FROM products ORDER BY random() LIMIT 3").fetchall()
