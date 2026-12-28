"""Orders, in memory: {id: {"item", "cents"}}."""
ORDERS = {1: {"item": "mug", "cents": 1250}, 2: {"item": "tee", "cents": 2400}}


def get(order_id):
    return ORDERS.get(order_id)


def add(item, cents):
    order_id = max(ORDERS, default=0) + 1
    ORDERS[order_id] = {"item": item, "cents": cents}
    return order_id
