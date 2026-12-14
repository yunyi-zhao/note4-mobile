"""拍小票入库：照片预处理、Claude 请求参数、入库和保质期、撤销、网页 / 小程序接口。Claude 全部用假的。"""

import base64
import io
from datetime import timedelta
from types import SimpleNamespace

import pytest
from PIL import Image

from app import clock, db, inventory, llm, receipts
from app.receipts import ReceiptItem, ReceiptReading, SkippedLine


def _jpeg(w: int, h: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(out, "JPEG")
    return out.getvalue()


def _reading(purchased_on=None) -> ReceiptReading:
    return ReceiptReading(
        store="Sainsbury's", purchased_on=purchased_on,
        items=[
            ReceiptItem(lines=["TTD F/RANGE EGGS X12"], name="散养鸡蛋", quantity=12, unit="个", location="冷藏",
                        shelf_days=21, note=None),
            ReceiptItem(lines=["MADEO PANCHETTA 250G", "MADEO PANCHETTA 250G"], name="意式培根", quantity=2,
                        unit="盒", location="冷藏", shelf_days=14, note="250g×2"),
            ReceiptItem(lines=["JS FT BANANASX5"], name="香蕉", quantity=5, unit="根", location="其他",
                        shelf_days=5, note=None),
        ],
        skipped=[SkippedLine(text="*BLUE T CHC BZ/B10CL", reason="酒"),
                 SkippedLine(text="*WEBBOX STICKS X14", reason="猫粮")],
        unclear=["GRESS PLM&HOISN SAUC 可能是鸭肉配的酱"],
    )


class FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def parse(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _install(monkeypatch, *replies):
    db.set_setting("anthropic_api_key", "sk-ant-test")
    msgs = FakeMessages(replies)
    fake = SimpleNamespace(beta=SimpleNamespace(messages=msgs))
    fake.with_options = lambda **kw: fake
    monkeypatch.setattr(llm, "_client", lambda key, base: fake)
    return msgs


def _reply(reading, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, parsed_output=reading, content=[], model="claude-sonnet-5-5",
                           usage=SimpleNamespace(input_tokens=9000, output_tokens=3000))


def test_prepare_photo_fits_sonnet_limits():
    out = Image.open(io.BytesIO(receipts.prepare_photo(_jpeg(3024, 4032))))
    w, h = out.size
    assert max(w, h) <= receipts.MAX_EDGE
    assert -(-w // 28) * -(-h // 28) <= receipts.MAX_VISUAL_TOKENS
    assert h > w and h > 2000  # 没缩得太狠，小字还看得清
    small = Image.open(io.BytesIO(receipts.prepare_photo(_jpeg(1280, 1707))))
    assert small.size == (1280, 1707)  # 本来就在上限内的不缩
    with pytest.raises(receipts.ReceiptError):
        receipts.prepare_photo(b"not an image")


def test_process_adds_items_with_estimated_expiry(monkeypatch):
    msgs = _install(monkeypatch, _reply(_reading()))
    rec = receipts.process([_jpeg(800, 1600), _jpeg(800, 1600)])
    call = msgs.calls[0]
    assert call["model"] == "claude-sonnet-5-5" and call["output_config"] == {"effort": "high"}
    assert call["thinking"] == {"type": "adaptive"} and call["output_format"] is ReceiptReading
    assert call["fallbacks"] == "default"
    content = call["messages"][0]["content"]
    assert [b["type"] for b in content] == ["image", "image", "text"] and "2 张照片" in content[-1]["text"]

    items = {it.name: it for it in inventory.list_items()}
    today = clock.today()
    eggs = items["散养鸡蛋"]
    assert eggs.quantity == 12 and eggs.location == "冷藏" and eggs.expiry_estimated
    assert eggs.expires_on == (today + timedelta(days=21)).isoformat()
    assert items["香蕉"].location == "其他" and items["意式培根"].note == "250g×2"
    assert len(rec.item_ids) == 3 and rec.purchased_on == today.isoformat()
    assert "放进库存 3 样" in rec.message() and "2 行没放" in rec.message()
    ev = db.recent_events(1)[0]
    assert ev["source"] == "receipt" and "散养鸡蛋" in ev["reply"]


def test_prompt_lists_users_own_storage_habits(monkeypatch):
    inventory.apply_ops([inventory.ItemOp(action="add", name="鸡蛋", location="冷藏"),
                         inventory.ItemOp(action="add", name="五花肉", location="冷冻")])
    msgs = _install(monkeypatch, _reply(_reading()), _reply(_reading()))
    receipts.process([_jpeg(600, 900)])
    text = msgs.calls[0]["messages"][0]["content"][-1]["text"]
    assert "鸡蛋（冷藏）" in text and "五花肉（冷冻）" in text
    # 小票加进来的（AI 决定放哪的）不算用户习惯
    receipts.process([_jpeg(600, 900)])
    text = msgs.calls[1]["messages"][0]["content"][-1]["text"]
    assert "鸡蛋（冷藏）" in text and "香蕉" not in text and "散养鸡蛋" not in text


def test_expiry_counts_from_receipt_date(monkeypatch):
    bought = clock.today() - timedelta(days=3)
    _install(monkeypatch, _reply(_reading(purchased_on=bought.isoformat())))
    receipts.process([_jpeg(600, 900)])
    eggs = next(it for it in inventory.list_items() if it.name == "散养鸡蛋")
    assert eggs.expires_on == (bought + timedelta(days=21)).isoformat()
    # 看错的日期（未来、很久以前）按今天算
    assert receipts._purchase_date(_reading(purchased_on="2031-01-01")) == clock.today()
    assert receipts._purchase_date(_reading(purchased_on="1999-01-01")) == clock.today()


def test_retry_after_truncated_output_and_errors(monkeypatch):
    msgs = _install(monkeypatch, _reply(None, stop="max_tokens"), _reply(_reading()))
    rec = receipts.process([_jpeg(600, 900)])
    assert len(msgs.calls) == 2 and len(rec.item_ids) == 3

    _install(monkeypatch, _reply(None, stop="refusal"))
    with pytest.raises(receipts.ReceiptError, match="拒绝"):
        receipts.process([_jpeg(600, 900)])

    db.set_setting("anthropic_api_key", "")
    with pytest.raises(receipts.ReceiptError, match="Anthropic API key"):
        receipts.process([_jpeg(600, 900)])
    with pytest.raises(receipts.ReceiptError, match="最多"):
        receipts.process([_jpeg(10, 10)] * (receipts.MAX_PHOTOS + 1))


def test_undo_removes_only_items_still_in_stock(monkeypatch):
    _install(monkeypatch, _reply(_reading()))
    rec = receipts.process([_jpeg(600, 900)])
    banana = next(it for it in inventory.list_items() if it.name == "香蕉")
    inventory.delete_item(banana.id)
    old = inventory.apply_ops([inventory.ItemOp(action="add", name="牛奶")])
    assert receipts.latest().id == rec.id
    assert receipts.undo(rec.id) == 2
    assert [it.name for it in inventory.list_items()] == ["牛奶"] and old.created[0]
    assert receipts.undo(rec.id) == -1 and receipts.latest() is None


def test_web_upload_and_page(client, monkeypatch):
    _install(monkeypatch, _reply(_reading()))
    r = client.post("/receipts", files=[("photos", ("a.jpg", _jpeg(600, 900), "image/jpeg")),
                                        ("photos", ("b.jpg", _jpeg(600, 900), "image/jpeg"))],
                    follow_redirects=False)
    assert r.status_code == 303 and "%E6%94%BE%E8%BF%9B" in r.headers["location"]  # “放进”
    page = client.get("/fridge").text
    assert "最近一张小票" in page and "意式培根" in page and "猫粮" in page and "拿不准" in page
    rec = receipts.latest()
    r = client.post(f"/receipts/{rec.id}/undo", follow_redirects=False)
    assert r.status_code == 303 and not inventory.list_items()


def test_app_upload(client, monkeypatch):
    msgs = _install(monkeypatch, _reply(_reading()))
    headers = {"X-App-Token": db.get_setting("device_token")}
    photo = "data:image/jpeg;base64," + base64.b64encode(_jpeg(600, 900)).decode()
    r = client.post("/api/app/receipts", json={"photos": [photo]}, headers=headers).json()
    assert r["ok"] and len(r["receipt"]["added"]) == 3 and r["receipt"]["skipped"][0]["reason"] == "酒"
    assert len(msgs.calls) == 1
    r = client.post(f"/api/app/receipts/{r['receipt']['id']}/undo", headers=headers).json()
    assert r["ok"] and "3 样" in r["message"]
    db.set_setting("anthropic_api_key", "")
    r = client.post("/api/app/receipts", json={"photos": [photo]}, headers=headers).json()
    assert not r["ok"] and "Anthropic" in r["message"]
