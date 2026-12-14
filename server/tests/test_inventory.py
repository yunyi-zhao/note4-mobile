from datetime import timedelta

from app import inventory
from app.inventory import ItemOp, days_text


def _d(n):
    return (inventory.today() + timedelta(days=n)).isoformat()


def test_add_update_remove_cycle():
    r = inventory.apply_ops([ItemOp(action="add", name="牛奶", quantity=2, unit="盒", location="冷藏",
                                    expires_on=_d(5), expiry_estimated=True)])
    assert r.changes and r.changes[0].startswith("+ 牛奶")
    milk = inventory.list_items()[0]
    assert milk.quantity == 2 and milk.expiry_estimated

    r = inventory.apply_ops([ItemOp(action="update", item_id=milk.id, name="牛奶", quantity=1)])
    assert "2盒→1盒" in r.changes[0]
    assert inventory.get_item(milk.id).quantity == 1

    # 数量改成 0 等于吃完
    r = inventory.apply_ops([ItemOp(action="update", item_id=milk.id, name="牛奶", quantity=0)])
    assert r.changes == ["− 牛奶"]
    assert inventory.list_items() == []


def test_match_by_name_when_id_missing_or_wrong():
    inventory.apply_ops([ItemOp(action="add", name="鸡蛋", quantity=10, unit="个")])
    r = inventory.apply_ops([ItemOp(action="remove", item_id=999, name="鸡蛋")])
    assert r.changes == ["− 鸡蛋"]


def test_unknown_item_is_skipped_not_created():
    r = inventory.apply_ops([ItemOp(action="remove", item_id=None, name="榴莲")])
    assert r.changes == [] and "榴莲" in r.skipped[0]
    assert inventory.list_items() == []


def test_invalid_date_and_location_are_sanitized():
    inventory.apply_ops([ItemOp(action="add", name="豆腐", expires_on="下周二", location=None)])
    it = inventory.list_items()[0]
    assert it.expires_on is None and it.location == "冷藏"


def test_expiring_and_sorting():
    inventory.apply_ops([
        ItemOp(action="add", name="A", expires_on=_d(10)),
        ItemOp(action="add", name="B", expires_on=_d(-1)),
        ItemOp(action="add", name="C", expires_on=_d(2)),
        ItemOp(action="add", name="D"),
    ])
    items = inventory.list_items()
    assert [i.name for i in items] == ["B", "C", "A", "D"]
    assert [i.name for i in inventory.expiring(items, 3)] == ["B", "C"]


def test_days_text():
    assert days_text(-2) == "过期2天"
    assert days_text(0) == "今天到期"
    assert days_text(1) == "明天到期"
    assert days_text(5) == "剩5天"
    assert days_text(None) == "未知"
