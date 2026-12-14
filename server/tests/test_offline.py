"""电脑不在线时设备自己干活：离线包、字库、补交离线时说的话（offline.py）。"""
import struct
import time
from datetime import datetime, timedelta

from app import alarms, assistant, clock, db, offline, timers, todos


def _result(**kw):
    base = {"fridge": [], "todos": [], "memos": [], "timer": None, "claude_task": None, "escalate": None,
            "weather_place": None, "show": None, "reply": "好的"}
    base.update(kw)
    return base


def test_kit_needs_a_key_and_can_be_turned_off(client, device_headers):
    cfg = client.get("/api/device/config", headers=device_headers).json()
    assert cfg["offline"] is None                      # 没有 DeepSeek key：不能离线
    assert client.get("/api/device/offline/kit", headers=device_headers).status_code == 404

    db.set_setting("deepseek_api_key", "sk-main-key-123456")
    v1 = client.get("/api/device/config", headers=device_headers).json()["offline"]["v"]
    kit = client.get("/api/device/offline/kit", headers=device_headers).json()
    assert kit["v"] == v1 and kit["key"] == "sk-main-key-123456"
    assert kit["host"] == "api.deepseek.com" and kit["chat"].endswith("/v1/messages")
    req = kit["request"]
    assert req["tool_choice"] == {"type": "tool", "name": "respond"} and req["thinking"] == {"type": "disabled"}
    assert "离线模式" in req["system"]
    content = req["messages"][0]["content"]
    for placeholder in ("{{NOW}}", "{{HISTORY}}", "{{TEXT}}"):
        assert placeholder in content
    assert "{{WEATHER}}" not in content and "{{SNAPSHOT}}" not in content
    assert kit["screens"][0] == "home"

    assert offline.kit_version() == v1                 # 数据没变，版本不变（设备不用重写 flash）
    todos.add("买牛奶")
    v2 = offline.kit_version()
    assert v2 != v1
    db.set_setting("offline_deepseek_key", "sk-device-only-999")  # 单独给设备的 key 优先
    assert offline.kit_version() != v2 and offline.kit()["key"] == "sk-device-only-999"

    db.set_setting("offline_enabled", "0")             # 关掉：设备下次同步删掉存着的 key
    assert client.get("/api/device/config", headers=device_headers).json()["offline"] is None
    assert client.get("/api/device/offline/kit", headers=device_headers).status_code == 404


def test_device_can_fill_the_request_template():
    """设备不解析请求体，直接在 JSON 文本里替换占位符（offline.cc BuildRequest）：替换完必须还是合法 JSON。"""
    import json
    db.set_setting("deepseek_api_key", "sk-main-key-123456")
    todos.add("带\"引号\"和\\反斜杠的待办")
    text = json.dumps(offline.kit()["request"], ensure_ascii=False, separators=(",", ":"))
    fills = {"{{NOW}}": "2026-12-03 16:05（周四）", "{{HISTORY}}": "最近对话：用户：明天\"八点\" / 你：好的\n",
             "{{TEXT}}": "提醒我买\\牛奶\t谢谢"}
    for k, v in fills.items():
        assert text.count(k) == 1
        text = text.replace(k, json.dumps(v, ensure_ascii=False)[1:-1], 1)
    body = json.loads(text)
    content = body["messages"][0]["content"]
    assert fills["{{TEXT}}"] in content and fills["{{NOW}}"] in content and fills["{{HISTORY}}"] in content
    assert "引号" in content  # 待办那一行本身是 JSON，引号保持转义（和在线时一样）
    assert body["tools"][0]["name"] == "respond" and body["model"].startswith("deepseek")


def test_font_pack_layout():
    data = offline.font_pack()
    assert data[:4] == b"NFP1"
    n, m = struct.unpack_from("<HB", data, 4)
    cps = struct.unpack_from(f"<{n}H", data, 8 + 8 * m)
    assert list(cps) == sorted(cps) and ord("好") in cps and ord("A") in cps and ord("，") in cps
    end = 0
    for i in range(m):
        h, row_bytes, line_h, _, off = struct.unpack_from("<BBBBI", data, 8 + 8 * i)
        assert 14 <= h <= 30 and row_bytes in (2, 3) and line_h > h - 4
        end = off + n + n * h * row_bytes
        k = cps.index(ord("好"))
        glyph = data[off + n + k * h * row_bytes: off + n + (k + 1) * h * row_bytes]
        assert any(glyph) and data[off + k] >= 14  # 有墨迹，宽度像个汉字
    assert end == len(data)


def test_replay_runs_offline_commands_at_the_time_they_were_said(client, device_headers):
    spoken = time.time() - 3 * 3600  # 三小时前电脑没开时说的
    due = datetime.fromtimestamp(spoken, clock.tz()) + timedelta(hours=5)
    items = [
        {"id": "1764770000-1", "t": spoken, "text": "五小时后提醒我关窗",
         "result": _result(todos=[{"action": "add", "title": "关窗", "due_date": due.strftime("%Y-%m-%d"),
                                   "due_time": due.strftime("%H:%M"), "remind": True}],
                           reply="好的，到时候提醒你关窗")},
        {"id": "1764770000-2", "t": spoken + 60, "text": "倒计时十分钟",
         "result": _result(timer={"action": "start_countdown", "seconds": 600}, reply="开始倒计时十分钟")},
        {"id": "1764770000-3", "t": spoken + 120, "text": "英伟达今天股价多少",
         "result": _result(escalate="查英伟达今天的股价", reply="电脑开了以后帮你查")},
    ]
    r = client.post("/api/device/offline/sync", json={"items": items}, headers=device_headers)
    assert r.status_code == 200
    assert r.json()["applied"] == [i["id"] for i in items]

    t = next(t for t in todos.list_open() if t.title == "关窗")
    assert t.remind and t.due_time == due.strftime("%H:%M")
    tm = timers.recent(seconds=6 * 3600)[0]           # 计时从说话那一刻算，已经结束了
    assert abs(tm.end() - (spoken + 60 + 600)) < 2
    with db.connect() as conn:
        events = conn.execute("SELECT transcript, detail FROM events WHERE source = 'voice' ORDER BY id").fetchall()
        research_rows = conn.execute("SELECT COUNT(*) FROM research").fetchone()[0]
    assert [e["transcript"] for e in events] == [i["text"] for i in items]
    assert all('"offline": true' in e["detail"] for e in events)
    assert "2 小时" in events[2]["detail"] and research_rows == 0  # 太久以前问的，不补查
    convo = assistant._recent_conversation()
    assert convo == [] or all(text != "五小时后提醒我关窗" for _, text in convo)  # 记在说话的时刻，早已过了 10 分钟

    page = client.get("/").text  # 网页“最近记录”里标出是离线时说的
    assert "电脑离线时设备直连 DeepSeek 说的" in page and "五小时后提醒我关窗" in page

    again = client.post("/api/device/offline/sync", json={"items": items[:1]}, headers=device_headers).json()
    assert again["applied"] == ["1764770000-1"]       # 交两次只执行一次
    assert sum(1 for t in todos.list_open() if t.title == "关窗") == 1


def test_offline_alarm_acks_reach_the_real_reminder(client, device_headers):
    spoken = time.time() - 60
    due = datetime.now(clock.tz()) + timedelta(minutes=30)
    item = {"id": "1764779999-1", "t": spoken, "text": "半小时后提醒我关火",
            "result": _result(todos=[{"action": "add", "title": "关火", "due_date": due.strftime("%Y-%m-%d"),
                                      "due_time": due.strftime("%H:%M"), "remind": True}])}
    client.post("/api/device/offline/sync", json={"items": [item]}, headers=device_headers)
    listed = client.get("/api/device/alarms", headers=device_headers).json()["alarms"]
    real = next(a for a in listed if a["title"] == "关火")
    assert real["id"].startswith("todo-")
    # 设备离线时响过、按了“完成”，确认在补交之后才送到
    r = client.post("/api/device/alarm/ack", json={"id": "off-1764779999-1-0", "action": "done"},
                    headers=device_headers)
    assert r.status_code == 200
    assert all(t.title != "关火" for t in todos.list_open())
    assert all(a["title"] != "关火" for a in client.get("/api/device/alarms", headers=device_headers).json()["alarms"])
    assert alarms.ack("off-unknown-0", "done") == "已关闭"  # 没补交过的离线提醒：什么都不改


def test_bad_offline_result_is_logged_not_retried(client, device_headers):
    item = {"id": "1764770001-1", "t": time.time(), "text": "乱七八糟", "result": {"reply": 5, "todos": "x"}}
    r = client.post("/api/device/offline/sync", json={"items": [item]}, headers=device_headers).json()
    assert r["applied"] == ["1764770001-1"]
    with db.connect() as conn:
        row = conn.execute("SELECT reply FROM events WHERE transcript = '乱七八糟'").fetchone()
    assert "格式不对" in row["reply"]


def test_clock_at_overrides_now():
    t = time.time() - 86400
    with clock.at(t):
        assert abs(clock.now().timestamp() - t) < 1 and clock.epoch() == t
    assert abs(clock.epoch() - time.time()) < 1
