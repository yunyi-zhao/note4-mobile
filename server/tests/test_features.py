from datetime import date, datetime, timedelta
from datetime import time as dtime
from types import SimpleNamespace

import pytest

from app import alarms, assistant, clock, db, inventory, llm, memos, render, screens, timers, todos, weather
from app.assistant import AssistantResult
from app.inventory import ItemOp
from app.memos import MemoOp
from app.timers import TimerOp
from app.todos import TodoOp


# ---------------------------------------------------------------- 时间

def test_posix_tz_and_lunar():
    assert clock.posix_tz("Europe/London") == "GMT0BST,M3.5.0/1,M10.5.0"
    assert clock.posix_tz("Asia/Shanghai") == "CST-8"
    assert clock.lunar_text(date(2026, 11, 29)) == "农历十月廿一"
    assert clock.lunar_text(date(2026, 2, 17)) == "农历正月初一"


def test_timezone_follows_weather_then_setting():
    assert clock.tz_name() == "Europe/London"
    db.set_setting("weather_tz", "Asia/Tokyo")
    assert clock.tz_name() == "Asia/Tokyo"
    db.set_setting("timezone", "America/New_York")
    assert clock.tz_name() == "America/New_York"


# ---------------------------------------------------------------- 待办

def test_next_date_rules():
    fri = date(2026, 11, 27)
    assert todos.next_date(fri, "workdays") == date(2026, 11, 30)
    assert todos.next_date(date(2026, 1, 31), "monthly") == date(2026, 2, 28)
    assert todos.next_date(date(2028, 2, 29), "yearly") == date(2029, 2, 28)


def test_time_only_todo_goes_to_today_or_tomorrow(monkeypatch):
    _at(monkeypatch, clock.today(), "15:00")  # 别跨零点（00:03 的“5 分钟前”是昨天 23:58）
    now = clock.now()
    past = (now - timedelta(minutes=5)).strftime("%H:%M")
    t = todos.get(todos.add("测试", None, past, True))
    assert t.due_date == (now.date() + timedelta(days=1)).isoformat()


def test_repeating_completion_and_missed_rollover():
    today = clock.today()
    tid = todos.add("吃药", today.isoformat(), "08:00", True, "daily")
    assert "下次" in todos.complete(tid)
    assert todos.get(tid).due_date == (today + timedelta(days=1)).isoformat()
    # 一周前就错过的每日提醒，自动滚到今天或明天
    old = todos.add("喝水", (today - timedelta(days=7)).isoformat(), "00:00", True, "daily")
    todos.list_open()
    assert date.fromisoformat(todos.get(old).due_date) >= today


def test_todo_ops_add_complete_delete():
    r = todos.apply_ops([TodoOp(action="add", title="买牛奶"),
                         TodoOp(action="add", title="开会", due_date=clock.today().isoformat(), due_time="15:00",
                                remind=True)])
    assert len(r.changes) == 2
    r = todos.apply_ops([TodoOp(action="complete", title="买牛奶"), TodoOp(action="delete", title="不存在")])
    assert r.changes[0].startswith("✓ 买牛奶") and "不存在" in r.skipped[0]


# ---------------------------------------------------------------- 提醒

def test_alarm_schedule_and_ack_flow():
    ringing = clock.now() - timedelta(seconds=20)  # 正在响（过点 30 分钟内都还在列表里）
    tid = todos.add("打电话", ringing.date().isoformat(), ringing.strftime("%H:%M"), True)
    todos.add("不响铃", ringing.date().isoformat(), ringing.strftime("%H:%M"), False)
    ups = alarms.upcoming()
    assert [a.title for a in ups] == ["打电话"]
    a = ups[0]
    assert alarms.ack(a.id, "snooze") == "10 分钟后再提醒"
    ups2 = alarms.upcoming()
    assert ups2 and ups2[0].id != a.id and ups2[0].at > a.at  # 推迟后是新的提醒 id
    alarms.ack(ups2[0].id, "done")
    assert alarms.upcoming() == [] and todos.get(tid).done


def _at(monkeypatch, d: date, hm: str) -> None:
    h, m = (int(x) for x in hm.split(":"))
    monkeypatch.setattr(clock, "now", lambda: datetime(d.year, d.month, d.day, h, m, tzinfo=clock.tz()))


def test_daily_done_after_rollover_keeps_the_next_reminder(monkeypatch):
    """2026-11-29：每天 22:00 吃维生素，23:32 说“今天的吃过了”——那时已经自动推到 30 号，
    完成又把它推到 1 号，30 号晚上就没响。现在算 29 号那次，30 号照常响。"""
    d0 = clock.today()
    d1, d2 = d0 + timedelta(days=1), d0 + timedelta(days=2)
    tid = todos.add("吃维生素片", d0.isoformat(), "22:00", True, "daily")
    _at(monkeypatch, d0, "23:32")
    todos.list_open()  # 22:30 后自动推到明天
    assert todos.get(tid).due_date == d1.isoformat()
    assert "照常提醒" in todos.complete(tid)
    assert todos.get(tid).due_date == d1.isoformat()
    assert "已经记过" in todos.complete(tid)  # 再说一遍也不往后推
    assert todos.get(tid).due_date == d1.isoformat()
    _at(monkeypatch, d1, "22:00")
    assert [a.title for a in alarms.upcoming()] == ["吃维生素片"]
    # 第二天按时吃了：推到后天；同一天又说一遍不再推
    _at(monkeypatch, d1, "21:50")
    todos.complete(tid)
    assert todos.get(tid).due_date == d2.isoformat()
    todos.complete(tid)
    assert todos.get(tid).due_date == d2.isoformat()


def test_done_past_midnight_counts_for_last_night(monkeypatch):
    d0 = clock.today()
    d1 = d0 + timedelta(days=1)
    tid = todos.add("吃维生素片", d0.isoformat(), "22:00", True, "daily")
    _at(monkeypatch, d1, "00:30")  # 昨晚 22:00 那次没确认，已经推到今天
    todos.complete(tid)
    assert todos.get(tid).due_date == d1.isoformat()  # 今晚照常
    _at(monkeypatch, d1, "20:00")  # 今晚提前吃了：离今晚那次近，算今晚的
    todos.complete(tid)
    assert todos.get(tid).due_date == (d1 + timedelta(days=1)).isoformat()


def test_alarm_ack_done_uses_the_occurrence_in_its_id(monkeypatch):
    d0 = clock.today()
    d1 = d0 + timedelta(days=1)
    tid = todos.add("吃药", d0.isoformat(), "08:00", True, "daily")
    _at(monkeypatch, d0, "08:00")
    aid = alarms.upcoming()[0].id
    _at(monkeypatch, d0, "08:40")  # 确认晚到（设备离线时攒着的），这时已经推到明天
    alarms.ack(aid, "done")
    assert todos.get(tid).due_date == d1.isoformat()
    _at(monkeypatch, d1, "08:00")
    aid = alarms.upcoming()[0].id
    alarms.ack(aid, "done")
    assert todos.get(tid).due_date == (d1 + timedelta(days=1)).isoformat()


def test_missed_alarm_still_rings_late_and_snooze_survives_rollover(monkeypatch, client, device_headers):
    d0 = clock.today()
    tid = todos.add("吃维生素片", d0.isoformat(), "22:00", True, "daily")
    _at(monkeypatch, d0, "22:20")  # 设备 22:00 在重启 / 没联网，回来时还要补响
    ups = alarms.upcoming()
    assert [a.title for a in ups] == ["吃维生素片"]
    # 设备来取提醒画面 = 响了：最近记录里留一条（只记一次）
    for _ in range(2):
        client.get(f"/api/device/frame?view=alarm&alarm={ups[0].id}", headers=device_headers)
    rang = [e for e in db.recent_events(10) if e["source"] == "alarm"]
    assert len(rang) == 1 and "响铃：吃维生素片（22:00，晚了 20 分钟）" == rang[0]["reply"]
    alarms.ack(ups[0].id, "snooze")  # 22:20 稍后 10 分钟 → 22:30
    _at(monkeypatch, d0, "23:01")  # 以前 22:30 就会被推到明天，稍后的提醒也没了；现在从稍后的时间算 60 分钟
    assert [a.local().strftime("%H:%M") for a in alarms.upcoming()] == ["22:30"]
    assert todos.get(tid).due_date == d0.isoformat()
    _at(monkeypatch, d0, "23:31")  # 稍后的时间也过了 60 分钟：推到明天
    d1 = d0 + timedelta(days=1)
    assert [a.local() for a in alarms.upcoming()] == [datetime(d1.year, d1.month, d1.day, 22, 0, tzinfo=clock.tz())]
    assert todos.get(tid).due_date == d1.isoformat()


def test_dismissed_alarm_does_not_ring_again():
    ringing = clock.now() - timedelta(seconds=20)
    tid = todos.add("倒垃圾", ringing.date().isoformat(), ringing.strftime("%H:%M"), True)
    alarms.ack(alarms.upcoming()[0].id, "dismiss")
    assert alarms.upcoming() == [] and not todos.get(tid).done


def test_timer_phases_become_alarms():
    timers.start_pomodoro(25, 5, 2)
    ups = alarms.upcoming()
    assert [a.kind for a in ups] == ["timer"] * 3 and "第1轮专注结束" in ups[0].title
    assert "专注 1/2" in timers.status_text()
    timers.start_countdown(60, "煮鸡蛋")  # 新计时替换旧的
    assert [a.title for a in alarms.upcoming()] == ["煮鸡蛋的1分钟倒计时到了"]
    assert timers.apply(TimerOp(action="cancel")).changes == ["⏹ 已取消计时"]
    assert alarms.upcoming() == []


# ---------------------------------------------------------------- 备忘录

def test_memo_ops():
    r = memos.apply_ops([MemoOp(action="add", title="护照", body="护照在书房抽屉")])
    assert r.changes == ["+ 备忘 护照"]
    mid = memos.list_memos()[0].id
    memos.apply_ops([MemoOp(action="update", memo_id=mid, body="护照在卧室保险箱")])
    assert memos.get(mid).body == "护照在卧室保险箱" and memos.get(mid).title == "护照"
    assert memos.apply_ops([MemoOp(action="delete", memo_id=mid)]).changes == ["− 备忘 护照"]


# ---------------------------------------------------------------- 天气

FAKE_GEO = {"results": [
    {"name": "Chelmsford", "latitude": 42.6, "longitude": -71.4, "timezone": "America/New_York",
     "admin1": "Massachusetts", "country": "United States"},
    {"name": "Chelmsford", "latitude": 51.73575, "longitude": 0.46958, "timezone": "Europe/London",
     "admin1": "England", "country": "United Kingdom"}]}
FAKE_FORECAST = {
    "current": {"temperature_2m": 9.6, "apparent_temperature": 8.4, "relative_humidity_2m": 98,
                "weather_code": 61, "wind_speed_10m": 6.8},
    "daily": {"time": ["2026-11-29", "2026-11-30"], "weather_code": [61, 0], "temperature_2m_max": [9.9, 12.0],
              "temperature_2m_min": [6.1, 5.0], "precipitation_probability_max": [92, 0],
              "sunrise": ["2026-11-29T07:39"], "sunset": ["2026-11-29T15:53"]},
    "hourly": {"time": ["2026-11-29T15:00"], "temperature_2m": [9.0], "precipitation_probability": [50],
               "precipitation": [0.1], "weather_code": [61]}}


def test_weather_place_search_and_forecast(monkeypatch):
    calls = []

    def fake_get(url, params):
        calls.append(url)
        return FAKE_GEO if "geocoding" in url else FAKE_FORECAST
    monkeypatch.setattr(weather, "_get_json", fake_get)
    p = weather.set_place_by_query("Chelmsford, United Kingdom")
    assert p.country == "United Kingdom" and clock.tz_name() == "Europe/London"
    w = weather.forecast()
    assert w.desc == "小雨" and w.icon == "rain" and w.days[1].icon == "sun" and w.sunrise == "07:39"
    n = len(calls)
    weather.forecast()  # 30 分钟内走缓存
    assert len(calls) == n
    assert "Chelmsford 现在 10°C 小雨" in weather.summary_for_prompt(w)


def test_hourly_weather_for_prompt():
    d0 = clock.today()
    times = [(datetime.combine(d0, dtime(0)) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(49)]
    codes, pops, rain = [], [], []
    for i in range(49):
        if i < 15:
            c, p, r = 0, 0, 0.0
        elif i < 18:
            c, p, r = 51, 70, 0.2
        elif i < 24:
            c, p, r = 3, 20, 0.0
        else:
            c, p, r = 61, 90, 0.5
        codes.append(c), pops.append(p), rain.append(r)
    data = {**FAKE_FORECAST, "timezone": "Europe/London",
            "current": {**FAKE_FORECAST["current"], "time": f"{d0.isoformat()}T13:15"},
            "hourly": {"time": times, "temperature_2m": [8.0 + (i % 3) for i in range(49)],
                       "precipitation_probability": pops, "precipitation": rain, "weather_code": codes}}
    w = weather._parse("Chelmsford", data)
    assert w.hours[0].time.endswith("T13:00") and len(w.hours) == 36 and w.tz == "Europe/London"
    # 天气页：现在这个小时 + 接下来 3 个小时；缓存旧了半小时以上时按现在的时间再筛
    nxt = weather.next_hours(w, 4, now=datetime.combine(d0, dtime(14, 10)))
    assert [t.hour for t, _ in nxt] == [14, 15, 16, 17] and nxt[1][1].code == 51
    w = weather._from_json(__import__("json").dumps(__import__("dataclasses").asdict(w)))  # 缓存来回不丢逐小时
    text = weather.hourly_for_prompt(w, now=datetime.combine(d0, dtime(13, 40)))
    assert text.startswith("今天 13:00–15:00 晴"), text
    assert "今天 15:00–18:00 小毛毛雨" in text and "降水概率70%" in text and "共0.6mm" in text
    assert "今天 18:00–24:00 阴" in text and "明天 00:00–24:00 小雨" in text
    assert "后天" not in text
    assert "\n逐小时（Chelmsford 当地时间）：" in weather.summary_for_prompt(w)
    # 旧缓存（没有 hours 字段）照样能读
    assert weather._from_json('{"place": "X", "temp": 1, "feels": null, "humidity": null, "wind": null, '
                              '"code": 0, "desc": "晴", "icon": "sun"}').hours == []


# ---------------------------------------------------------------- AI 提供方

def test_inline_refs_removes_defs():
    schema = llm.inline_refs(AssistantResult.model_json_schema())
    assert "$defs" not in str(schema) and "$ref" not in str(schema)
    assert schema["properties"]["todos"]["items"]["properties"]["repeat"]["enum"][0] == "none"


def test_deepseek_path_forces_respond_tool():
    seen = {}

    class FakeMessages:
        def create(self, **kw):
            seen.update(kw)
            block = SimpleNamespace(type="tool_use", name="respond", input={"reply": "好的", "fridge": []})
            return SimpleNamespace(content=[block], stop_reason="tool_use", model="deepseek-flash")

    client = SimpleNamespace(messages=FakeMessages())
    data, model = llm._deepseek(client, "deepseek-flash", "off", "sys", "hi", AssistantResult)
    assert data.reply == "好的" and model == "deepseek-flash"
    assert seen["tool_choice"] == {"type": "tool", "name": "respond"} and seen["thinking"] == {"type": "disabled"}


def test_deepseek_parallel_respond_calls_are_merged():
    # V4.1-Flash-1214 会并行调用工具：一句话的几件事拆成几次 respond，一模一样的那次只算一遍
    todo = {"reply": "好的，明早八点提醒你。", "todos": [{"action": "add", "title": "买牛奶", "due_date": "2026-12-15",
                                                     "due_time": "08:00", "remind": True}], "show": "todos"}
    memo = {"reply": "护照位置记下了。", "memos": [{"action": "add", "title": "护照", "body": "书房第二个抽屉"}],
            "show": "memos"}
    blocks = [SimpleNamespace(type="tool_use", name="respond", input=x) for x in (todo, memo, todo)]

    class FakeMessages:
        def create(self, **kw):
            return SimpleNamespace(content=blocks, stop_reason="tool_use", model="deepseek-flash")

    data, _ = llm._deepseek(SimpleNamespace(messages=FakeMessages()), "deepseek-flash", "off", "sys", "hi",
                              AssistantResult)
    assert [t.title for t in data.todos] == ["买牛奶"] and [m.title for m in data.memos] == ["护照"]
    assert data.reply == "好的，明早八点提醒你。护照位置记下了。" and data.show == "todos" and data.timer is None


def test_provider_and_model_selection():
    assert llm.provider() == "claude" and llm.current_model() == "claude-haiku-5-5"
    db.set_setting("ai_provider", "deepseek")
    assert llm.current_model() == "deepseek-flash"
    with pytest.raises(llm.LLMError, match="DeepSeek API key"):
        llm.structured("s", "u", AssistantResult)
    assert llm._fallback_kwargs("claude-haiku-5-5") == {}
    assert llm._fallback_kwargs("claude-sonnet-5-5")["fallbacks"] == "default"


# ---------------------------------------------------------------- 助手

def test_assistant_applies_every_domain(monkeypatch):
    monkeypatch.setattr(weather, "_get_json", lambda url, params: FAKE_GEO if "geocoding" in url else FAKE_FORECAST)
    tomorrow = (clock.today() + timedelta(days=1)).isoformat()
    captured = {}

    def fake_structured(system, user, schema):
        captured["user"] = user
        return AssistantResult(
            fridge=[ItemOp(action="add", name="牛奶", quantity=2, unit="盒")],
            todos=[TodoOp(action="add", title="起床", due_date=tomorrow, due_time="07:00", remind=True)],
            memos=[MemoOp(action="add", title="车位", body="B2 层 C 区")],
            timer=TimerOp(action="start_countdown", seconds=600),
            weather_place="Chelmsford, United Kingdom",
            reply="都记好了。"), "claude-haiku-5-5"
    monkeypatch.setattr(llm, "structured", fake_structured)
    out = assistant.run("一句话说了好多事")
    assert not out.error and out.reply == "都记好了。" and out.show == "weather"
    assert len(out.changes) == 5, out.changes
    assert inventory.list_items()[0].name == "牛奶" and todos.list_open()[0].remind
    assert "用户说：一句话说了好多事" in captured["user"] and "现在：" in captured["user"]
    # 第二句能看到上一句的对话
    assistant.run("再来一句")
    assert "最近对话" in captured["user"] and "都记好了" in captured["user"]


def test_unconfirmed_alarm_rings_again_every_few_minutes(monkeypatch, client, device_headers):
    """2026-12-02：只说一句话容易错过。没人按键的提醒设备每 5 分钟再响，最多到过点 60 分钟；每次在最近记录里留一条。"""
    alarms._rang.clear()  # 别的测试记过同一个 id（每个测试都是新库，id 会重复）
    d0 = clock.today()
    todos.add("吃维生素片", d0.isoformat(), "22:00", True, "daily")
    _at(monkeypatch, d0, "22:00")
    cfg = client.get("/api/device/config", headers=device_headers).json()
    assert cfg["alarm_repeat_s"] == 300 and cfg["alarm_repeat_window_s"] == 600  # 最多响 3 次：过点、+5、+10 分钟
    aid = alarms.upcoming()[0].id
    for ring in (0, 1, 1):  # 同一次重复的画面取两遍只记一条
        r = client.get(f"/api/device/frame?view=alarm&alarm={aid}&ring={ring}", headers=device_headers)
        assert r.status_code == 200
    rang = [e["reply"] for e in db.recent_events(10) if e["source"] == "alarm"]
    assert rang == ["再次响铃：吃维生素片（22:00，第 2 次，前面都没人确认）", "响铃：吃维生素片（22:00）"]
    _at(monkeypatch, d0, "22:55")  # 一小时内还在列表里，设备照样能再响
    assert [a.id for a in alarms.upcoming()] == [aid]
    db.set_setting("alarm_repeat_minutes", "0")
    assert client.get("/api/device/config", headers=device_headers).json()["alarm_repeat_s"] == 0
    img = screens.render_alarm("吃维生素片", clock.now(), "todo", render.DeviceStatus(), ring=2, repeat_minutes=5)
    assert img.size == (render.W, render.H)


def test_unconfirmed_alarm_stops_after_three_rings(monkeypatch, client, device_headers):
    """2026-12-05：一直响太烦。没人确认的提醒一共最多响 3 次（次数在设置里改），最后一次写明“先不响了”。"""
    alarms._rang.clear()
    d0 = clock.today()
    todos.add("交水电费", d0.isoformat(), "20:00", True)
    _at(monkeypatch, d0, "20:00")
    aid = alarms.upcoming()[0].id
    assert not alarms.is_last_ring(0) and not alarms.is_last_ring(1) and alarms.is_last_ring(2)
    for ring in (0, 1, 2):
        assert client.get(f"/api/device/frame?view=alarm&alarm={aid}&ring={ring}", headers=device_headers).status_code == 200
    rang = [e["reply"] for e in db.recent_events(10) if e["source"] == "alarm"]
    assert "第 3 次" in rang[0] and "最后一次" in rang[0] and "最后一次" not in rang[1]
    # 固件：过点 + n × 间隔 ≤ 过点 + 窗口 才再响 → n 只能是 1、2
    repeat_s, window = 300, alarms.repeat_window_s()
    assert [n for n in range(1, 13) if n * repeat_s <= window] == [1, 2]
    assert [t.title for t in todos.list_open()] == ["交水电费"]  # 不响了，待办还在

    db.set_setting("alarm_max_rings", "1")  # 只响一次
    assert client.get("/api/device/config", headers=device_headers).json()["alarm_repeat_window_s"] == 0
    db.set_setting("alarm_max_rings", "99")  # 最多 12 次，而且不超过过点 60 分钟（之后提醒就不在列表里了）
    db.set_setting("alarm_repeat_minutes", "10")
    assert alarms.max_rings() == 12 and alarms.repeat_window_s() == alarms.GRACE_S
