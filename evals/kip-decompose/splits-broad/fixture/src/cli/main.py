"""python -m src.cli.main ID: print an order."""
import sys

from src.db import orders


def line(order):
    return f"{order['item']}: ${order['cents'] / 100:.2f}"


if __name__ == "__main__":
    order = orders.get(int(sys.argv[1]))
    print(line(order) if order else "no such order")
