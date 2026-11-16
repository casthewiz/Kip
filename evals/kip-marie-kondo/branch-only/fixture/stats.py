"""Small statistics helpers."""


def mean(values):
    # Add up all the values and divide by how many there are
    total = 0
    for v in values:
        total = total + v
    return total / len(values)


def old_median(values):  # unused since the 2024 report rewrite
    s = sorted(values)
    return s[len(s) // 2]
