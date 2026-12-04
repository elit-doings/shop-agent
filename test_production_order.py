import ast
from datetime import datetime
from pathlib import Path

BOT_FILE = Path(__file__).parent / "bot.py"

source = BOT_FILE.read_text(encoding="utf-8")
tree = ast.parse(source)

function_node = next(
    node for node in tree.body
    if isinstance(node, ast.FunctionDef)
    and node.name == "place_order"
)

function_source = ast.get_source_segment(source, function_node)

saved_orders = []
notifications = []

def load_json(path, default):
    return list(saved_orders)

def save_json(path, data):
    saved_orders[:] = data

def notify_owner(message):
    notifications.append(message)

environment = {
    "CATALOG": {
        "rice": {"price": 1000},
        "beans": {"price": 800}
    },
    "BUSINESS": {"delivery_fee": 500},
    "ORDERS_FILE": "test_orders.json",
    "datetime": datetime,
    "load_json": load_json,
    "save_json": save_json,
    "notify_owner": notify_owner
}

exec(compile(function_source, "production_place_order.py", "exec"), environment)

place_order = environment["place_order"]

import pytest


@pytest.mark.parametrize(
    "quantity",
    [1, 2, 10, "1", "5", " 2 "]
)
def test_valid_quantities(quantity):
    saved_orders.clear()
    notifications.clear()

    result = place_order(
        "Test Customer",
        "Test Address",
        [{"name": "rice", "quantity": quantity}],
        "08000000000"
    )

    assert result.startswith("ORDER SAVED.")
    assert len(saved_orders) == 1
    assert len(notifications) == 1


@pytest.mark.parametrize(
    "quantity",
    [0, -1, -10, "0", "-5", "two", "2.5",
     2.5, True, False, None, [], {}]
)
def test_invalid_quantities(quantity):
    saved_orders.clear()
    notifications.clear()

    result = place_order(
        "Test Customer",
        "Test Address",
        [{"name": "rice", "quantity": quantity}],
        "08000000000"
    )

    assert result.startswith("ERROR:")
    assert len(saved_orders) == 0
    assert len(notifications) == 0


def test_order_total_and_saved_details():
    saved_orders.clear()
    notifications.clear()

    result = place_order(
        "Test Customer",
        "Test Address",
        [{"name": "rice", "quantity": 2}],
        "08000000000"
    )

    assert result.startswith("ORDER SAVED.")
    assert len(saved_orders) == 1

    order = saved_orders[0]

    assert order["name"] == "Test Customer"
    assert order["address"] == "Test Address"
    assert order["phone"] == "08000000000"
    assert order["items"] == ["2 x Rice = ₦2000"]
    assert order["total"] == 2500
    assert order["status"] == "waiting for payment"


def test_multiple_item_order_total():
    saved_orders.clear()
    notifications.clear()

    result = place_order(
        "Test Customer",
        "Test Address",
        [
            {"name": "rice", "quantity": 2},
            {"name": "beans", "quantity": 3}
        ],
        "08000000000"
    )

    assert result.startswith("ORDER SAVED.")
    assert len(saved_orders) == 1

    order = saved_orders[0]

    assert order["items"] == [
        "2 x Rice = ₦2000",
        "3 x Beans = ₦2400"
    ]
    assert order["total"] == 4900


def test_unknown_product_is_rejected():
    saved_orders.clear()
    notifications.clear()

    result = place_order(
        "Test Customer",
        "Test Address",
        [{"name": "unknown_product", "quantity": 1}],
        "08000000000"
    )

    assert result.startswith("ERROR:")
    assert len(saved_orders) == 0
    assert len(notifications) == 0


def test_owner_notification_content():
    saved_orders.clear()
    notifications.clear()

    place_order(
        "Test Customer",
        "Test Address",
        [{"name": "rice", "quantity": 2}],
        "08000000000"
    )

    assert len(notifications) == 1

    message = notifications[0]

    assert "NEW ORDER #1" in message
    assert "Test Customer" in message
    assert "Test Address" in message
    assert "TOTAL: ₦2500" in message
    assert "Customer ID: 08000000000" in message

