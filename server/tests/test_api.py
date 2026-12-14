from urllib.parse import unquote
from datetime import timedelta

from fastapi.testclient import TestClient

from app import ai_models, assistant, audio, clock, db, deepseek, inventory, llm, todos
from app.assistant import AssistantResult
from app.inventory import ItemOp
from app.todos import TodoOp
from conftest import sine


def test_device_api_requires_token(client):
    assert client.get("/api/device/frame").status_code == 401
    assert client.get("/api/device/frame", headers={"X-Device-Token": "nope"}).status_code == 401


def test_frame_screens_and_not_modified(client, device_headers):
    r = client.get("/api/device/frame?screen=0", headers=device_headers)
    assert r.status_code == 200 and len(r.content) == 15000
    assert r.headers["x-page"] == "home" and r.headers["x-clock"] == "8,0,232,88"
    assert int(r.headers["x-screens"]) == 6 and int(r.headers["x-time"]) > 0
    h = r.headers["x-frame-hash"]
    assert client.get(f"/api/device/frame?screen=0&have={h}", headers=device_headers).status_code == 304
    pages_seen = [client.get(f"/api/device/frame?screen={i}", headers=device_headers).headers["x-page"]
                  for i in range(6)]
    assert pages_seen == ["home", "claude", "todos", "fridge", "memos", "weather"]
    r = client.get("/api/device/frame?screen=6", headers=device_headers)  # 越界就绕回
    assert r.headers["x-page"] == "home" and "x-clock" in r.headers
    assert db.get_device("test-dev")["battery"] == 77


def test_page_order_setting(client, device_headers):
    db.set_setting("pages", "weather,home")
    assert client.get("/api/device/frame?screen=0", headers=device_headers).headers["x-page"] == "weather"
    assert client.get("/api/device/frame?screen=0", headers=device_headers).headers["x-screens"] == "2"


def test_config_glyphs_patch(client, device_headers):
    cfg = client.get("/api/device/config", headers=device_headers).json()
    assert cfg["tz"] == "GMT0BST,M3.5.0/1,M10.5.0" and cfg["clock_24h"] and cfg["patch_rect"] == [0, 236, 400, 64]
    g = client.get("/api/device/glyphs", headers=device_headers)
    assert g.content[:4] == b"GLY1" and g.headers["x-glyph-hash"] == cfg["glyph_hash"]
    p = client.get("/api/device/patch/listening", headers=device_headers)
    assert p.headers["x-rect"] == "0,236,400,64" and len(p.content) == 3200


def test_alarms_and_ack(client, device_headers):
    ringing = clock.now() - timedelta(seconds=20)
    tid = todos.add("吃药", ringing.date().isoformat(), ringing.strftime("%H:%M"), True)
    lst = client.get("/api/device/alarms", headers=device_headers).json()
    assert len(lst["alarms"]) == 1 and lst["alarms"][0]["kind"] == "todo"
    aid = lst["alarms"][0]["id"]
    r = client.get(f"/api/device/frame?view=alarm&alarm={aid}", headers=device_headers)
    assert r.status_code == 200 and r.headers["x-view"] == "alarm"
    r = client.post("/api/device/alarm/ack", json={"id": aid, "action": "done"}, headers=device_headers)
    assert r.json()["ok"] and todos.get(tid).done
    assert client.get("/api/device/alarms", headers=device_headers).json()["alarms"] == []


def test_alarm_audio(client, device_headers, monkeypatch):
    monkeypatch.setattr(deepseek, "synthesize", lambda text, voice=None: sine(24000, 300, 1.0))
    ringing = clock.now() - timedelta(seconds=20)
    todos.add("吃药", ringing.date().isoformat(), ringing.strftime("%H:%M"), True)
    aid = client.get("/api/device/alarms", headers=device_headers).json()["alarms"][0]["id"]
    a = client.get(f"/api/device/alarm/{aid}/audio", headers=device_headers)
    assert a.status_code == 200 and abs(len(a.content) // 2 - 16800) <= 2


def test_voice_pipeline_with_mocks(client, device_headers, monkeypatch):
    calls = {}

    def fake_asr(wav):
        calls["asr"] = len(wav)
        return "放了两盒牛奶，明早七点提醒我起床"

    def fake_structured(system, user, schema):
        calls["ai"] = user
        tomorrow = (clock.today() + timedelta(days=1)).isoformat()
        return AssistantResult(
            fridge=[ItemOp(action="add", name="牛奶", quantity=2, unit="盒")],
            todos=[TodoOp(action="add", title="起床", due_date=tomorrow, due_time="07:00", remind=True)],
            show="todos", reply="好的，牛奶放好了，明早七点叫你。"), "claude-haiku-5-5"

    monkeypatch.setattr(deepseek, "transcribe", fake_asr)
    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(deepseek, "synthesize", lambda text, voice=None: sine(24000, 300, 1.5))

    wav = audio.build_wav(sine(16000, 220, 1.0), 16000)
    r = client.post("/api/device/voice?beep=900&wait=300", content=wav,
                    headers={**device_headers, "X-Audio-Rate": "16000", "Content-Type": "audio/wav"})
    body = r.json()
    assert r.status_code == 200, body
    assert body["timings_ms"]["dev_beep"] == 900 and body["timings_ms"]["dev_wait"] == 300
    assert not body["error"] and len(body["changes"]) == 2 and body["screen"] == 2  # todos 是第 3 屏（首页、Claude 之后）
    assert "用户说：放了两盒牛奶" in calls["ai"]
    a = client.get(body["audio"]["url"], headers=device_headers)
    assert a.status_code == 200 and abs(len(a.content) // 2 - (24000 + 800)) <= 2
    assert client.get("/api/device/frame?view=voice", headers=device_headers).status_code == 200
    assert [i.name for i in inventory.list_items()] == ["牛奶"]


def test_voice_returns_before_tts_finishes(client, device_headers, monkeypatch):
    import threading
    db.set_setting("deepseek_api_key", "sk-test")
    release = threading.Event()

    def slow_tts(text, voice=None):
        assert release.wait(5), "设备请求应在合成完成前就返回"
        return sine(24000, 300, 1.0)

    monkeypatch.setattr(deepseek, "transcribe", lambda wav: "现在几点")
    monkeypatch.setattr(llm, "structured", lambda s, u, schema: (AssistantResult(reply="下午三点。"), "m"))
    monkeypatch.setattr(deepseek, "synthesize", slow_tts)
    wav = audio.build_wav(sine(16000, 220, 1.0), 16000)
    body = client.post("/api/device/voice", content=wav, headers=device_headers).json()
    assert body["reply"] == "下午三点。" and body["audio"]["url"]
    assert client.get("/api/device/frame?view=voice", headers=device_headers).status_code == 200
    release.set()
    a = client.get(body["audio"]["url"], headers=device_headers)
    assert a.status_code == 200 and abs(len(a.content) // 2 - (16000 + 800)) <= 2

    # 合成失败：音频地址给 404，设备就只显示文字
    monkeypatch.setattr(deepseek, "synthesize", lambda text, voice=None: (_ for _ in ()).throw(
        deepseek.SpeechError("x")))
    body = client.post("/api/device/voice", content=wav, headers=device_headers).json()
    assert client.get(body["audio"]["url"], headers=device_headers).status_code == 404


def test_silence_skips_asr(client, device_headers, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("ASR should not be called for silence")
    monkeypatch.setattr(deepseek, "transcribe", boom)
    monkeypatch.setattr(deepseek, "synthesize", lambda text, voice=None: sine(24000, 300, 0.5))
    wav = audio.build_wav(sine(16000, 220, 1.0, amp=0.0), 16000)
    body = client.post("/api/device/voice", content=wav, headers=device_headers).json()
    assert body["error"] and "没有听到" in body["reply"]


def test_missing_keys_give_readable_error(client, device_headers):
    wav = audio.build_wav(sine(16000, 220, 1.0), 16000)
    body = client.post("/api/device/voice", content=wav, headers=device_headers).json()
    assert body["error"] and "DeepSeek API key" in body["reply"] and body["audio"] is None


def test_web_pages_forms_and_lan_auth(client, device_headers, monkeypatch):
    for path in ("/", "/todos", "/memos", "/fridge", "/settings", "/preview/screen/0.png",
                 "/preview/voice.png", "/preview/alarm.png"):
        assert client.get(path).status_code == 200, path
    assert client.post("/todos", data={"title": "买菜", "due_date": "", "due_time": "", "repeat": "none"},
                       follow_redirects=False).status_code == 303
    assert client.post("/memos", data={"title": "", "body": "钥匙在门口抽屉"}, follow_redirects=False).status_code == 303
    assert client.post("/items", data={"name": "酸奶", "quantity": "4", "unit": "杯", "location": "冷藏",
                                       "expires_on": "", "note": ""}, follow_redirects=False).status_code == 303
    assert "钥匙在门口抽屉" in client.get("/memos").text and "买菜" in client.get("/todos").text

    from app import weather
    monkeypatch.setattr(weather, "_get_json", lambda url, params: {"results": [
        {"name": "Chelmsford", "latitude": 51.7, "longitude": 0.47, "timezone": "Europe/London",
         "admin1": "England", "country": "United Kingdom"}]})
    assert "England" in client.get("/settings?q=Chelmsford").text
    client.post("/settings/weather", data={"name": "Chelmsford", "lat": "51.7", "lon": "0.47",
                                           "tz": "Europe/London", "admin1": "England", "country": "United Kingdom"})
    assert db.get_setting("weather_name") == "Chelmsford"

    from app.main import app
    token = device_headers["X-Device-Token"]
    with TestClient(app, client=("192.168.1.50", 5555)) as lan:
        assert lan.get("/").status_code == 401
        r = lan.get(f"/?t={token}", follow_redirects=False)
        assert r.status_code == 303 and "fridge_auth" in r.headers["set-cookie"]
        assert lan.get("/").status_code == 200  # cookie 已保存


def test_settings_ai_and_general(client):
    r = client.post("/settings/ai", data={"assistant_model": "deepseek-v4-pro", "assistant_effort": "high",
                                          "research_model": "deepseek-flash", "research_effort": "max",
                                          "receipt_model": "claude-opus-5-5", "receipt_effort": "off",
                                          "anthropic_api_key": "sk-ant-test-1234567890abcd", "deepseek_api_key": "",
                                          "tts_voice": "tide"}, follow_redirects=False)
    assert llm.provider() == "deepseek" and ai_models.choice("assistant") == ("deepseek-v4-pro", "high")
    assert ai_models.choice("research") == ("claude-sonnet-5-5", "low")  # 联网查询不能选 DeepSeek，不保存
    assert ai_models.choice("receipt") == ("claude-opus-5-5", "high")    # Opus 不能不思考，换成这件事的默认
    assert "Opus 5.5 不支持" in unquote(r.headers["location"])
    page = client.get("/settings").text
    assert 'name="assistant_model"' in page and "Claude Fable 5.2" in page
    assert "abcd" in page and "sk-ant-test-1234567890abcd" not in page
    client.post("/settings/general", data={"timezone": "Asia/Shanghai", "time_format": "12", "warn_days": "2",
                                           "sleep_seconds": "900", "snooze_minutes": "5", "clock_minutes": "1",
                                           "public_host": "", "pages_order": "home,weather,todos"})
    assert clock.tz_name() == "Asia/Shanghai" and not clock.use_24h()
    assert db.get_setting("pages") == "home,weather,todos" and db.get_setting("snooze_minutes") == "5"


def test_text_command(client, monkeypatch):
    monkeypatch.setattr(llm, "structured", lambda s, u, schema: (AssistantResult(reply="现在是下午三点。"), "m"))
    r = client.post("/command", data={"text": "几点了"}, follow_redirects=False)
    assert r.status_code == 303 and "%E7%8E%B0%E5%9C%A8" in r.headers["location"]
    assert assistant._recent_conversation()[-1] == ("assistant", "现在是下午三点。")


def test_nfc_opens_what_the_device_shows(client, device_headers):
    from app.main import app
    cfg = client.get("/api/device/config", headers=device_headers).json()
    assert cfg["nfc_url"].endswith("/nfc?t=" + device_headers["X-Device-Token"])

    def tap() -> str:
        return client.get("/nfc", follow_redirects=False).headers["location"]

    assert tap() == "/"  # 设备还没取过画面
    lst = client.get("/api/device/frame?screen=0", headers=device_headers)
    shown = [lst.headers["x-page"]]
    hashes = {}
    for i in range(1, int(lst.headers["x-screens"])):
        r = client.get(f"/api/device/frame?screen={i}", headers=device_headers)
        page = r.headers["x-page"]
        shown.append(page)
        hashes.setdefault(page, (i, r.headers["x-frame-hash"]))
        assert tap() == {"todos": "/todos", "fridge": "/fridge", "memos": "/memos", "weather": "/#weather"}.get(page, "/")
    assert "fridge" in shown
    client.get("/api/device/frame?view=voice", headers=device_headers)
    assert tap() == "/#events"
    ringing = clock.now() - timedelta(seconds=20)
    tid = todos.add("吃药", ringing.date().isoformat(), ringing.strftime("%H:%M"), True)
    aid = client.get("/api/device/alarms", headers=device_headers).json()["alarms"][0]["id"]
    client.get(f"/api/device/frame?view=alarm&alarm={aid}", headers=device_headers)
    assert tap() == f"/todos#todo-{tid}"
    assert f'id="todo-{tid}"' in client.get("/todos").text
    # 响完翻回冰箱页：画面和之前一样（304）也要记下来
    i, h = hashes["fridge"]
    r = client.get(f"/api/device/frame?screen={i}&have={h}", headers=device_headers)
    assert r.status_code == 304 and r.headers["x-page"] == "fridge"
    assert tap() == "/fridge"
    # 手机第一次碰（局域网、没有 cookie）：先登录再跳
    token = device_headers["X-Device-Token"]
    with TestClient(app, client=("192.168.1.50", 5555)) as lan:
        r = lan.get(f"/nfc?t={token}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/nfc" and "fridge_auth" in r.headers["set-cookie"]
        assert lan.get("/nfc", follow_redirects=False).headers["location"].startswith("/")
