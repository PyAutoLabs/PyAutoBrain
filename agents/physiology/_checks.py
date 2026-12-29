"""Small checks on the JSON the software-only pilots and Digestion read."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_number(value, low=0.0):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and low <= value <= 1e300
    )


def is_count(value, low=1):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


def texts(value, label, empty=False):
    require(
        isinstance(value, list) and (value or empty) and all(map(is_text, value)),
        f"{label} must be a list of nonempty text",
    )


def fields(value, expected, label):
    require(isinstance(value, dict), f"{label}: expected an object")
    require(
        set(value) == set(expected),
        f"{label}: missing or unknown fields {sorted(set(value) ^ set(expected))}",
    )
