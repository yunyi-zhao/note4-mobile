"""微信小程序接口 /api/app/…（不调用真实 API）。"""

import hashlib

import pytest
from fastapi.testclient import TestClient

from app import db, llm, ota, voice, weather
from app.assistant import AssistantResult


@pytest.fixture
def app_headers():
    return {"X-App-Token": db.get_setting("device_token")}


def test_requires_token(client):
    assert client.get("/api/app/hello").status_code == 401
    assert client.get("/api/app/hello", headers={"X-App-Token": "nope"}).status_code == 401


def test_lan_phone_with_token_skips_cookie_auth(app_headers):
    """手机在局域网里（非本机地址），只带令牌头，不走网页那套 ?t= / cookie。"""
    from app.main import app
    with TestClient(app, client=("192.168.178.50", 50000)) as lan:
        assert lan.get("/api/app/hello").status_code == 401
        r = lan.get("/api/app/hello", headers=app_headers)
        assert r.status_code == 200 and r.json()["ok"] is True


def test_overview_and_command(client, app_headers, monkeypatch):
    seen = {}

    def fake_structured(system, user, schema):
        seen["user"] = user
        return AssistantResult(reply="好的，记下了。"), "m"

    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(db, "get_setting", _with_keys(db.get_setting))
    r = client.post("/api/app/command", json={"text": "现在几点"}, headers=app_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["reply"] == "好的，记下了。" and body["error"] is False
    ov = client.get("/api/app/overview", headers=app_headers).json()
    assert ov["events"][0]["source_text"] == "小程序"
    assert ov["events"][0]["transcript"] == "现在几点"
    assert ov["device"] is None and ov["weather"] is None
    assert client.post("/api/app/command", json={"text": ""}, headers=app_headers).status_code == 422


def test_command_never_launches_claude(client, app_headers, monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "run_text", lambda text, o, d, allow: calls.append(allow) or voice.VoiceOutcome(
        transcript=text, reply="ok"))
    client.post("/api/app/command", json={"text": "去墨水屏项目里修个 bug"}, headers=app_headers)
    assert calls == [False]


def _with_keys(orig):
    def get(key):
        if key in ("deepseek_api_key", "anthropic_api_key"):
            return "sk-test"
        return orig(key)
    return get


def test_todos_crud(client, app_headers):
    r = client.post("/api/app/todos", json={"title": "买牛奶", "due_date": "2030-01-02", "due_time": "07:30",
                                            "remind": True, "repeat": "none"}, headers=app_headers)
    assert r.status_code == 200
    tid = r.json()["id"]
    lst = client.get("/api/app/todos", headers=app_headers).json()
    assert [t["title"] for t in lst["open"]] == ["买牛奶"]
    assert lst["open"][0]["remind"] is True and lst["open"][0]["due_time"] == "07:30"
    assert {"value": "daily", "label": "每天"} in lst["repeats"]
    r = client.put(f"/api/app/todos/{tid}", json={"title": "买两盒牛奶", "due_date": "bad", "due_time": "",
                                                  "remind": True, "repeat": "weekly"}, headers=app_headers)
    assert r.status_code == 200
    t = client.get("/api/app/todos", headers=app_headers).json()["open"][0]
    assert t["title"] == "买两盒牛奶" and t["due_date"] is None and t["remind"] is False  # 没时间就不能响铃
    assert client.post(f"/api/app/todos/{tid}/complete", headers=app_headers).json()["ok"]
    lst = client.get("/api/app/todos", headers=app_headers).json()
    assert lst["open"] == [] and lst["done"][0]["id"] == tid
    assert client.delete(f"/api/app/todos/{tid}", headers=app_headers).json()["ok"]
    assert client.put("/api/app/todos/999", json={"title": "x"}, headers=app_headers).status_code == 404
    assert client.post("/api/app/todos", json={"title": ""}, headers=app_headers).status_code == 422


def test_memos_crud(client, app_headers):
    mid = client.post("/api/app/memos", json={"body": "护照在书房第二个抽屉"}, headers=app_headers).json()["id"]
    memos = client.get("/api/app/memos", headers=app_headers).json()["memos"]
    assert memos[0]["title"] == "护照在书房第二个抽屉"[:12]
    client.put(f"/api/app/memos/{mid}", json={"title": "护照", "body": "卧室保险箱"}, headers=app_headers)
    m = client.get("/api/app/memos", headers=app_headers).json()["memos"][0]
    assert (m["title"], m["body"]) == ("护照", "卧室保险箱")
    client.delete(f"/api/app/memos/{mid}", headers=app_headers)
    assert client.get("/api/app/memos", headers=app_headers).json()["memos"] == []


def test_items_crud(client, app_headers):
    r = client.post("/api/app/items", json={"name": "牛奶", "quantity": 2, "unit": "盒", "location": "冷藏",
                                            "expires_on": "2000-01-01"}, headers=app_headers)
    assert r.status_code == 200
    data = client.get("/api/app/items", headers=app_headers).json()
    assert data["locations"] == ["冷藏", "冷冻", "其他"]
    it = data["items"][0]
    assert it["qty_text"] == "2盒" and it["level"] == "urgent" and it["days_text"].startswith("过期")
    r = client.put(f"/api/app/items/{it['id']}", json={"name": "酸奶", "quantity": 1, "unit": "盒",
                                                       "location": "冷冻", "expires_on": ""}, headers=app_headers)
    assert r.status_code == 200
    it = client.get("/api/app/items", headers=app_headers).json()["items"][0]
    assert (it["name"], it["location"], it["expires_on"], it["level"]) == ("酸奶", "冷冻", None, "")
    assert "移出" in client.post(f"/api/app/items/{it['id']}/consume", headers=app_headers).json()["message"]
    assert client.get("/api/app/items", headers=app_headers).json()["items"] == []
    assert client.put("/api/app/items/999", json={"name": "x"}, headers=app_headers).status_code == 404


def test_settings_roundtrip(client, app_headers, monkeypatch):
    s = client.get("/api/app/settings", headers=app_headers).json()
    assert s["ai"]["anthropic_status"] == "未填写"
    assert [p["key"] for p in s["pages"]["enabled"]][0] == "home"
    tasks = {t["key"]: t for t in s["ai"]["tasks"]}
    assert set(tasks) == {"assistant", "research", "receipt", "receipt_web"}
    assert [m["value"] for m in tasks["assistant"]["models"]][:4] == [
        "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"]
    assert [e["value"] for e in tasks["assistant"]["efforts"]["claude-opus-5-5"]] == [
        "low", "medium", "high", "xhigh", "max"]
    assert "off" not in [e["value"] for e in tasks["receipt_web"]["efforts"]["claude-haiku-5-5"]]
    r = client.put("/api/app/settings/ai", json={
        "tasks": {"assistant": {"model": "deepseek-flash", "effort": "medium"},
                  "receipt": {"model": "claude-fable-5-2", "effort": "max"}, "bogus": {"model": "x"}},
        "deepseek_api_key": " sk-abcd1234 ", "research_enabled": False, "voice": "tide"}, headers=app_headers)
    assert r.status_code == 200 and "不支持" in r.json()["message"]  # DeepSeek 没有 medium
    s = client.get("/api/app/settings", headers=app_headers).json()["ai"]
    tasks = {t["key"]: t for t in s["tasks"]}
    assert (tasks["assistant"]["model"], tasks["assistant"]["effort"]) == ("deepseek-flash", "low")
    assert (tasks["receipt"]["model"], tasks["receipt"]["effort"]) == ("claude-fable-5-2", "max")
    assert s["deepseek_status"] == "已填写（…1234）"
    assert s["research_enabled"] is False and s["voice"] == "tide"
    assert db.get_setting("deepseek_api_key") == "sk-abcd1234"
    client.delete("/api/app/settings/key/deepseek_api_key", headers=app_headers)
    assert db.get_setting("deepseek_api_key") == ""
    assert client.delete("/api/app/settings/key/device_token", headers=app_headers).status_code == 404

    assert client.put("/api/app/settings/general", json={"sleep_seconds": 60}, headers=app_headers).status_code == 422
    client.put("/api/app/settings/general", json={"sleep_seconds": 600, "time_format": "12"}, headers=app_headers)
    g = client.get("/api/app/settings", headers=app_headers).json()["general"]
    assert g["sleep_seconds"] == 600 and g["time_format"] == "12"

    client.put("/api/app/settings/pages", json={"pages": ["fridge", "home", "fridge", "nope"]}, headers=app_headers)
    assert db.get_setting("pages") == "fridge,home"
    assert client.put("/api/app/settings/pages", json={"pages": []}, headers=app_headers).status_code == 422

    monkeypatch.setattr(weather, "_get_json", lambda url, params: {"results": [
        {"name": "Chelmsford", "latitude": 51.73, "longitude": 0.47, "timezone": "Europe/London",
         "admin1": "England", "country": "United Kingdom"}]})
    res = client.get("/api/app/weather/search", params={"q": "Chelmsford"}, headers=app_headers).json()["results"]
    assert res[0]["tz"] == "Europe/London"
    r = client.put("/api/app/settings/weather", json=res[0], headers=app_headers)
    assert "Chelmsford" in r.json()["message"]
    assert client.get("/api/app/settings", headers=app_headers).json()["weather"]["place"]["name"] == "Chelmsford"


def test_device_status_ap_and_ssid(client, app_headers, device_headers):
    d = client.get("/api/app/device", headers=app_headers).json()
    assert d["device"] is None and d["ap"] is None and d["ota"]["state"] == "none"
    hdr = {**device_headers, "X-Device-Id": "note4-6ac124", "X-Rssi": "-58",
           "X-Ssid": "%E5%AE%B6%E9%87%8C-WiFi", "X-Fw": "20261129.221055"}
    assert client.get("/api/device/config", headers=hdr).status_code == 200
    d = client.get("/api/app/device", headers=app_headers).json()
    dev = d["device"]
    assert dev["id"] == "note4-6ac124" and dev["ssid"] == "家里-WiFi" and dev["signal"] == "强"
    assert dev["state"] == "online" and dev["firmware_text"] == "11-29 22:10"
    token = db.get_setting("device_token")
    assert d["ap"] == {"ssid": "NOTE4-6AC124",
                       "password": hashlib.sha256(f"note4-ap:{token}".encode()).hexdigest()[:10]}
    assert d["screens"][0] == {"index": 0, "page": "home", "label": "首页"}
    # 没带 X-Ssid 的请求不清掉记下的 Wi-Fi
    client.get("/api/device/config", headers={**hdr, "X-Ssid": ""})
    assert client.get("/api/app/device", headers=app_headers).json()["device"]["ssid"] == "家里-WiFi"


def test_ota_cancel(client, app_headers, monkeypatch):
    assert client.post("/api/app/ota/cancel", headers=app_headers).json()["message"] == "现在没有推送"
    monkeypatch.setattr(ota, "current", lambda: {"version": "20261130.100000"})
    cancelled = []
    monkeypatch.setattr(ota, "cancel", lambda: cancelled.append(1))
    assert "撤回" in client.post("/api/app/ota/cancel", headers=app_headers).json()["message"]
    assert cancelled == [1]


def test_screen_png(client, app_headers):
    for name in ("0", "voice", "alarm"):
        r = client.get(f"/api/app/screen/{name}.png", headers=app_headers)
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get("/api/app/screen/x.png", headers=app_headers).status_code == 404


def test_settings_page_shows_shared_data_folder(client):
    html = client.get("/settings").text
    assert "数据文件夹" in html and "Windows 和 Ubuntu 共用" in html and 'href="/pair"' in html
