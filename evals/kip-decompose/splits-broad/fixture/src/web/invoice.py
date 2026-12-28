"""An order's invoice page."""


def page(order):
    return f"<h1>Invoice</h1><p>{order['item']}</p><p>${order['cents'] / 100:.2f}</p>"
