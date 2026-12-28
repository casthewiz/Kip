"""The JSON API's handlers: each takes a request dict and returns (status, body)."""
from src.db import orders


def create(body):
    if not body.get("item") or not isinstance(body.get("cents"), int):
        return 400, {"error": "item and cents are required"}
    return 201, {"id": orders.add(body["item"], body["cents"])}


def show(order_id):
    order = orders.get(order_id)
    return (200, order) if order else (404, {"error": "no such order"})
