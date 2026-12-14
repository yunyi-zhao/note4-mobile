"""小票核对超市网站：Agent SDK 会话参数、按网站结果改库存、补进、用户改过的不动、出错、撤销。
不开真的 Claude Code：claude_agent_sdk.query 换成假的。"""

from datetime import date, timedelta
from types import SimpleNamespace

import claude_agent_sdk
import pytest

from app import clock, db, inventory, llm, receipt_web, receipts
from app.receipt_web import WebAdd, WebBatch, WebCheck
from app.receipts import ReceiptItem, ReceiptReading, SkippedLine


def _reading(n_items=2) -> ReceiptReading:
    items = [
        ReceiptItem(lines=["TTD F/RANGE EGGS X12"], name="散养鸡蛋", quantity=12, unit="个", location="其他",
                    shelf_days=21, note=None),
        ReceiptItem(lines=["JS CHICKEN WINGS"], name="鸡翅", quantity=1, unit="盒", location="冷藏",
                    shelf_days=3, note=None),
    ] + [ReceiptItem(lines=[f"ITEM {i}"], name=f"东西{i}", quantity=1, unit="个", location="冷藏", shelf_days=5,
                     note=None) for i in range(n_items - 2)]
    return ReceiptReading(store="Sainsbury's", purchased_on=None, items=items,
                          skipped=[SkippedLine(text="TTD BRWN SUGAR ORNGE", reason="还原不了"),
                                   SkippedLine(text="*FELIX SOUP X6", reason="猫粮")],
                          unclear=[])


def _save(reading=None) -> receipts.Receipt:
    return receipts.save(reading or _reading(), 2, {"model": "m"})


def _check(i, location, days, **kw) -> WebCheck:
    base = dict(index=i, found=True, product=f"P{i}", url=f"https://www.sainsburys.co.uk/p/{i}",
                storage="Keep refrigerated", life=None, location=location, shelf_days=days, name=None, note=None)
    base.update(kw)
    return WebCheck(**base)


@pytest.fixture
def logged_in(tmp_path, monkeypatch):
    """假装这台电脑的 Claude Code 登录过 claude.ai（不看真的 ~/.claude）。"""
    config = tmp_path / "claude-config"
    config.mkdir()
    (config / ".credentials.json").write_text("{}")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return config


@pytest.fixture
def agent(monkeypatch, logged_in):
    """假的 Agent SDK：记下每批的提示词和参数，按 replies 回结果。"""
    monkeypatch.delenv("FRIDGE_NO_AGENT", raising=False)
    calls, replies = [], []

    async def fake_query(*, prompt, options=None, transport=None):
        calls.append({"prompt": prompt, "options": options})
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        yield claude_agent_sdk.ResultMessage(
            subtype="success", duration_ms=60000, duration_api_ms=50000, is_error=False, num_turns=12,
            session_id="s", total_cost_usd=0.8, result="ok", structured_output=r.model_dump())

    monkeypatch.setattr(claude_agent_sdk, "query", fake_query)
    return SimpleNamespace(calls=calls, replies=replies)


def test_store_detection_and_url_guard():
    assert receipt_web.find_store("Sainsbury's SmartShop").label == "Sainsbury's"
    assert receipt_web.find_store("TESCO EXTRA").domain == "tesco.com"
    assert receipt_web.find_store("Corner shop") is None and receipt_web.find_store(None) is None
    s = receipt_web.find_store("sainsburys")
    assert receipt_web._allowed_url("https://www.sainsburys.co.uk/gol-ui/SearchResults/eggs", s)
    assert receipt_web._allowed_url("sainsburys.co.uk/x", s) and receipt_web._allowed_url("back", s)
    assert not receipt_web._allowed_url("https://evil.example/?sainsburys.co.uk", s)
    assert not receipt_web._allowed_url("https://mail.google.com", s)
    assert not receipt_web._allowed_url("https://sainsburys.co.uk.evil.example/", s)


def test_unavailable_reasons(monkeypatch, logged_in):
    assert "测试" in receipt_web.unavailable("Sainsbury's")  # conftest 关掉了
    monkeypatch.delenv("FRIDGE_NO_AGENT")
    assert receipt_web.unavailable("Sainsbury's") is None
    (logged_in / ".credentials.json").unlink()
    assert "/login" in receipt_web.unavailable("Sainsbury's")
    (logged_in / ".credentials.json").write_text("{}")
    assert "不认识" in receipt_web.unavailable("Corner shop")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    assert "claude.ai" in receipt_web.unavailable("Sainsbury's")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    db.set_setting("receipt_web_check", "0")
    assert "关掉" in receipt_web.unavailable("Sainsbury's")


def test_process_records_why_web_check_was_skipped(monkeypatch):
    db.set_setting("anthropic_api_key", "sk-ant-test")
    msgs = SimpleNamespace(parse=lambda **kw: SimpleNamespace(
        stop_reason="end_turn", parsed_output=_reading(), content=[], model="claude-sonnet-5-5",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1)))
    fake = SimpleNamespace(beta=SimpleNamespace(messages=msgs))
    fake.with_options = lambda **kw: fake
    monkeypatch.setattr(llm, "_client", lambda key, base: fake)
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (400, 600), "white").save(buf, "JPEG")
    rec = receipts.process([buf.getvalue()])
    assert rec.web == {"status": "off", "reason": "测试里不开 Claude Code 会话"}
    assert "没核对超市网站" in rec.message()


def test_agent_env_drops_parent_session(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent")
    env = receipt_web._agent_env()
    assert env["CLAUDE_CODE_SESSION_ID"] == "" and env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"


def test_web_check_updates_inventory(agent):
    rec = _save()
    agent.replies.append(WebBatch(
        browser_ok=True, problem=None,
        checks=[_check(0, "冷藏", 28, storage="Keep refrigerated after purchase", note="买回家冷藏"),
                _check(1, "冷藏", 4, life="Product life: 4 days")],
        add=[WebAdd(text="TTD BRWN SUGAR ORNGE", name="红糖橙子甜点", quantity=1, unit="盒", location="冷藏",
                    shelf_days=6, url="https://www.sainsburys.co.uk/p/x", storage="Keep refrigerated", note=None)]))
    assert receipt_web.start(rec.id) is None  # FRIDGE_NO_BACKGROUND：同步跑完

    call = agent.calls[0]
    opts = call["options"]
    assert opts.model == "claude-sonnet-5-5" and opts.effort == "high" and opts.thinking == {"type": "adaptive"}
    assert opts.extra_args["chrome"] is None and opts.setting_sources == []
    assert opts.permission_mode == "dontAsk" and all(t.startswith("mcp__claude-in-chrome__") for t in opts.allowed_tools)
    assert not any(t.endswith(("computer", "javascript_tool", "form_input")) for t in opts.allowed_tools)
    assert opts.output_format["type"] == "json_schema" and opts.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert "sainsburys.co.uk" in call["prompt"] and "TTD F/RANGE EGGS X12" in call["prompt"]
    assert "TTD BRWN SUGAR ORNGE" in call["prompt"]  # 最后一批带上没放的行

    bought = clock.today()
    items = {it.name: it for it in inventory.list_items()}
    assert items["散养鸡蛋"].location == "冷藏" and items["散养鸡蛋"].note == "买回家冷藏"
    assert items["散养鸡蛋"].expires_on == (bought + timedelta(days=28)).isoformat()
    assert items["鸡翅"].expires_on == (bought + timedelta(days=4)).isoformat()
    assert items["红糖橙子甜点"].location == "冷藏"

    rec = receipts.get(rec.id)
    assert rec.web["status"] == "done" and rec.web["done"] == 2 and rec.web["cost_usd"] == 0.8
    assert any("其他→冷藏" in c for c in rec.web["changes"]) and any("补进" in c for c in rec.web["changes"])
    d = rec.to_dict()
    assert len(d["added"]) == 3 and d["added"][0]["site"]["storage"] == "Keep refrigerated after purchase"
    assert d["added"][2]["site"]["by_web"] and [s["text"] for s in d["skipped"]] == ["*FELIX SOUP X6"]
    assert "核对完" in db.recent_events(1)[0]["reply"]
    # 撤销连补进的一起删
    assert receipts.undo(rec.id) == 3 and not inventory.list_items()


def test_batches_and_user_edits_are_kept(agent, monkeypatch):
    monkeypatch.setattr(receipt_web, "BATCH", 2)
    rec = _save(_reading(n_items=3))
    eggs_id = rec.item_ids[0]
    # 用户在核对之前自己改了鸡蛋（updated_at 晚于小票）
    with db.connect() as conn:
        conn.execute("UPDATE items SET location = '冷冻', updated_at = '2999-01-01T00:00:00' WHERE id = ?", (eggs_id,))
    agent.replies += [
        WebBatch(browser_ok=True, problem=None, checks=[_check(0, "冷藏", 28), _check(1, "冷藏", 4)], add=[]),
        WebBatch(browser_ok=True, problem=None, checks=[_check(2, "冷冻", 90), _check(0, "其他", 1)], add=[]),
    ]
    receipt_web.start(rec.id)
    assert len(agent.calls) == 2
    assert "ITEM 0" in agent.calls[1]["prompt"] and "TTD F/RANGE" not in agent.calls[1]["prompt"]
    assert "BRWN SUGAR" not in agent.calls[0]["prompt"] and "BRWN SUGAR" in agent.calls[1]["prompt"]
    items = {it.id: it for it in inventory.list_items()}
    assert items[eggs_id].location == "冷冻"  # 用户改的不动；第二批乱给的 index 0 也不算
    assert items[rec.item_ids[2]].location == "冷冻"


def test_browser_problem_marks_error_and_keeps_estimates(agent):
    rec = _save()
    agent.replies.append(WebBatch(browser_ok=False, problem="Chrome 扩展没连上", checks=[], add=[]))
    receipt_web.start(rec.id)
    rec = receipts.get(rec.id)
    assert rec.web["status"] == "error" and "没连上" in rec.web["error"] and "Chrome" in rec.web["error"]
    assert {it.name: it.location for it in inventory.list_items()}["散养鸡蛋"] == "其他"

    # 说浏览器有问题但找到了一些：照样用找到的
    agent.replies.append(WebBatch(browser_ok=False, problem="有两样进不了商品页",
                                  checks=[_check(0, "冷藏", 28), _check(1, "冷藏", 4, found=False)], add=[]))
    receipt_web.start(rec.id)
    w = receipts.get(rec.id).web
    assert w["status"] == "done" and w["problems"] == ["有两样进不了商品页"]
    assert {it.name: it.location for it in inventory.list_items()}["散养鸡蛋"] == "冷藏"

    agent.replies.append(RuntimeError("boom"))
    receipt_web.start(rec.id)
    assert receipts.get(rec.id).web["status"] == "error"


def test_interrupted_check_marked_failed(agent):
    rec = _save()
    receipt_web._save_web(rec.id, {"status": "running", "store": "Sainsbury's", "done": 0, "total": 2})
    receipt_web.mark_interrupted()
    w = receipts.get(rec.id).web
    assert w["status"] == "error" and "重启" in w["error"]


def test_fridge_page_shows_web_results(client, agent):
    rec = _save()
    agent.replies.append(WebBatch(browser_ok=True, problem=None,
                                  checks=[_check(0, "冷藏", 28), _check(1, "冷藏", 4, found=False, url=None)], add=[]))
    r = client.post(f"/receipts/{rec.id}/web", follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/receipts/{rec.id}/web").json()["status"] == "done"
    page = client.get("/fridge").text
    assert "已核对 Sainsbury" in page and "按网站改了什么" in page and "网站上没找到" in page
    assert "https://www.sainsburys.co.uk/p/0" in page
