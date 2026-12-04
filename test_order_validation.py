
import pytest


def validate_quantity(raw_qty):
    if raw_qty is None or isinstance(raw_qty, bool):
        return False

    if isinstance(raw_qty, int):
        qty = raw_qty

    elif isinstance(raw_qty, str):
        raw_qty = raw_qty.strip()

        if raw_qty.isdecimal():
            qty = int(raw_qty)
        else:
            return False

    else:
        return False

    return qty > 0


@pytest.mark.parametrize(
    "quantity",
    [1, 2, 10, "1", "5", " 2 "]
)
def test_valid_quantities(quantity):
    assert validate_quantity(quantity) is True


@pytest.mark.parametrize(
    "quantity",
    [0, -1, -10, "0", "-5", "two", "2.5",
     2.5, True, False, None, [], {}]
)
def test_invalid_quantities(quantity):
    assert validate_quantity(quantity) is False
