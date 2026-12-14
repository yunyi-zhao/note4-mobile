"""联网查询（Sonnet）：不调用真实 API，全部用假的客户端 / 假的 ask。"""
import time
from types import SimpleNamespace

from app import audio, db, deepseek, llm, research
from app.assistant import AssistantResult
from conftest import sine


def _wait_done(task_id: str, timeout: float = 5.0) -> research.Task:
    end = time.time() + timeout
    while time.time() < end:
        t = research.get(task_id)
        if t and t.status != "running":
            return t
        time.sleep(0.02)
    raise AssertionError("research task did not finish")


def test_voice_escalates_to_research_and_device_gets_result(client, device_headers, monkeypatch):
    db.set_setting("anthropic_api_key", "sk-ant-test")
    db.set_setting("deepseek_api_key", "sk-test")
    asked = {}

    src = "https://www.reuters.com/markets/nvda-close"

    def fake_ask(question, task):
        asked.update(question=question, task=task)
        return "据路透社，英伟达今天收涨百分之二。", {"usage": {"in": 1, "out": 1}, "searches": 1,
                                             "sources": [{"url": src, "title": "Reuters"}]}

    monkeypatch.setattr(deepseek, "transcribe", lambda wav: "英伟达今天股价怎么样")
    monkeypatch.setattr(llm, "structured", lambda s, u, schema: (AssistantResult(
        escalate="查英伟达今天的股价和涨跌", reply="好的，我上网查一下，查到了显示在屏幕上。"), "deepseek-flash"))
    monkeypatch.setattr(deepseek, "synthesize", lambda text, voice=None: sine(24000, 300, 0.5))
    monkeypatch.setattr(research, "ask", fake_ask)

    wav = audio.build_wav(sine(16000, 220, 1.0), 16000)
    body = client.post("/api/device/voice", content=wav, headers=device_headers).json()
    assert body["reply"].startswith("好的，我上网查一下") and body["task"]["wait_s"] > 0
    tid = body["task"]["id"]
    t = _wait_done(tid)
    assert t.status == "done" and asked == {"question": "英伟达今天股价怎么样", "task": "查英伟达今天的股价和涨跌"}

    # 设备还没来取：醒来同步时 /config 会补送
    assert client.get("/api/device/config", headers=device_headers).json()["result"] == tid
    st = client.get(f"/api/device/task/{tid}", headers=device_headers).json()
    assert st["status"] == "done" and st["audio"]["url"].endswith("/audio")
    assert client.get(st["audio"]["url"], headers=device_headers).status_code == 200
    assert t.sources == [{"url": src, "title": "Reuters"}]
    assert client.get("/api/device/frame?view=voice", headers=device_headers).status_code == 200
    assert client.get("/api/device/config", headers=device_headers).json()["result"] is None  # 已送达
    events = db.recent_events(5)
    assert any(e["source"] == "research" and "英伟达" in (e["reply"] or "") for e in events)
    # 屏幕上是查询结果：手机碰 NFC 直接打开来源网站；总览的记录里也列出来源
    assert client.get("/nfc", follow_redirects=False).headers["location"] == src
    assert f'href="{src}"' in client.get("/").text
    # 翻回首页后再碰就是首页
    client.get("/api/device/frame?screen=0", headers=device_headers)
    assert client.get("/nfc", follow_redirects=False).headers["location"] == "/"


def test_no_anthropic_key_explains_instead_of_researching(client, device_headers, monkeypatch):
    monkeypatch.setattr(llm, "structured", lambda s, u, schema: (AssistantResult(
        escalate="查今天的新闻", reply="好的，我上网查一下。"), "deepseek-flash"))
    from app import voice
    out = voice.run_text("今天有什么新闻")
    assert out.research_id is None and "Anthropic API key" in out.reply
    db.set_setting("anthropic_api_key", "sk-ant-test")
    db.set_setting("research_enabled", "0")
    out = voice.run_text("今天有什么新闻")
    assert out.research_id is None and "关掉" in out.reply


def test_final_text_and_clean():
    blocks = [SimpleNamespace(type="text", text="我先搜一下。"),
              SimpleNamespace(type="server_tool_use", name="web_search"),
              SimpleNamespace(type="web_search_tool_result"),
              SimpleNamespace(type="thinking"),
              SimpleNamespace(type="text", text="**英伟达**今天"),
              SimpleNamespace(type="text", text="收涨 2%，详见 https://example.com/x 。")]
    assert research.final_text(blocks) == "**英伟达**今天收涨 2%，详见 https://example.com/x 。"
    assert research.clean(research.final_text(blocks)) == "英伟达今天收涨 2%，详见 。"
    assert research.clean("- 第一行\n- 第二行 [BBC](https://bbc.co.uk)") == "第一行第二行 BBC"


def _cite(url, title=None):
    return SimpleNamespace(type="web_search_result_location", url=url, title=title, cited_text="…")


def _results(*urls):
    return SimpleNamespace(type="web_search_tool_result", content=[
        SimpleNamespace(type="web_search_result", url=u, title=f"T {u[-1]}") for u in urls])


def test_sources_follow_the_answers_citations():
    blocks = [SimpleNamespace(type="text", text="我先搜一下。", citations=[_cite("https://early.example/a")]),
              SimpleNamespace(type="server_tool_use", name="web_search"),
              _results("https://s.example/1", "https://s.example/2"),
              SimpleNamespace(type="text", text="英伟达收涨 2%", citations=[_cite("https://finance.example/n", "行情")]),
              SimpleNamespace(type="text", text="，", citations=None),
              SimpleNamespace(type="text", text="成交放量。", citations=[_cite("https://news.example/x"),
                                                                       _cite("https://finance.example/n", "行情")])]
    assert research.sources(blocks) == [{"url": "https://finance.example/n", "title": "行情"},
                                        {"url": "https://news.example/x", "title": ""}]
    # 回答没带引用：用搜索结果的顺序；搜索出错（content 不是列表）、不是网址的跳过
    blocks = [_results("https://s.example/1", "https://s.example/1"),
              SimpleNamespace(type="web_search_tool_result", content=SimpleNamespace(type="web_search_tool_result_error")),
              _results("javascript:x", "https://s.example/2"),
              SimpleNamespace(type="text", text="查到了。")]
    assert [s["url"] for s in research.sources(blocks)] == ["https://s.example/1", "https://s.example/2"]
    assert research.sources([SimpleNamespace(type="text", text="不用搜。")]) == []


def test_ask_continues_after_pause_turn(monkeypatch):
    db.set_setting("anthropic_api_key", "sk-ant-test")
    calls = []
    usage = SimpleNamespace(input_tokens=10, output_tokens=5)
    replies = [
        SimpleNamespace(stop_reason="pause_turn", usage=usage, content=[
            SimpleNamespace(type="server_tool_use", name="web_search")]),
        SimpleNamespace(stop_reason="end_turn", usage=usage, content=[
            SimpleNamespace(type="web_search_tool_result"),
            SimpleNamespace(type="text", text="查到了：今天伦敦有雨。")]),
    ]

    class FakeMessages:
        def create(self, **kw):
            calls.append(kw)
            return replies[len(calls) - 1]

    fake = SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages()))
    fake.with_options = lambda **kw: fake
    monkeypatch.setattr(llm, "_client", lambda key, base: fake)
    answer, info = research.ask("伦敦今天下雨吗", "查伦敦今天的天气新闻")
    assert answer == "查到了：今天伦敦有雨。" and info["searches"] == 1 and info["usage"] == {"in": 20, "out": 10}
    assert calls[0]["model"] == "claude-sonnet-5-5" and calls[0]["tools"][0]["type"] == "web_search_20260209"
    assert calls[0]["output_config"] == {"effort": "low"} and "tool_choice" not in calls[0]
    # 第二次请求把第一次的回答原样带回去，不另加用户消息
    second = calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant"] and len(second[1]["content"]) == 1


def test_interrupted_tasks_marked_failed():
    with db.connect() as conn:
        conn.execute("INSERT INTO research(id, device, question, task, status, created_at) "
                     "VALUES('x1', 'note4', 'q', 't', 'running', ?)", (db.now_iso(),))
    research.mark_interrupted()
    t = research.get("x1")
    assert t.status == "error" and "重启" in t.answer
