"""Pagination for list endpoints. Pages are numbered from 1."""


def page(items, number, size):
    start = (number - 1) * size
    return items[start:start + size]
