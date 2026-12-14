"""每件事选模型和思考力度（ai_models.py）以及它们怎么变成请求参数（llm.py）。不调真的 API。"""

from types import SimpleNamespace

import pytest

from app import ai_models, db, llm, offline
from app.assistant import AssistantResult


def test_defaults_and_old_settings():
    assert ai_models.choice("assistant") == ("claude-haiku-5-5", "low")
    assert ai_models.choice("research") == ("claude-sonnet-5-5", "low")
    assert ai_models.choice("receipt") == ("claude-sonnet-5-5", "high")
    assert ai_models.choice("receipt_web") == ("claude-sonnet-5-5", "high")
    # 2026-12-14 以前的设置照旧生效：DeepSeek 一直是不思考
    db.set_setting("ai_provider", "deepseek")
    db.set_setting("deepseek_model", "deepseek-v4-pro")
    assert ai_models.choice("assistant") == ("deepseek-v4-pro", "off")
    db.set_setting("ai_provider", "claude")
    db.set_setting("claude_model", "claude-sonnet-5-5")
    db.set_setting("claude_effort", "medium")
    assert ai_models.choice("assistant") == ("claude-sonnet-5-5", "medium")
    # 新设置优先
    ai_models.save("assistant", "claude-opus-5-5", "xhigh")
    assert ai_models.choice("assistant") == ("claude-opus-5-5", "xhigh")
    assert llm.provider() == "claude" and llm.current_model() == "claude-opus-5-5"


def test_save_checks_model_and_fixes_effort():
    assert "Opus 5.5 不支持" in ai_models.save("assistant", "claude-opus-5-5", "off")
    assert ai_models.choice("assistant") == ("claude-opus-5-5", "low")
    assert ai_models.save("receipt_web", "claude-haiku-5-5", "off").endswith("改成 high）")  # Claude Code 不给“不思考”
    with pytest.raises(ValueError):
        ai_models.save("research", "deepseek-flash", "low")
    with pytest.raises(ValueError):
        ai_models.save("nope", "claude-haiku-5-5", "low")
    # 数据库里的值不能用了（比如手改坏了）就回到默认
    db.set_setting("receipt_model", "claude-sonnet-3")
    db.set_setting("receipt_effort", "ultra")
    assert ai_models.choice("receipt") == ("claude-sonnet-5-5", "high")


def test_claude_params_per_model():
    off_haiku = llm.claude_params("claude-haiku-5-5", "off")
    assert off_haiku == {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}
    # Sonnet 5.5 不收 disabled，要 between_tools；fallback 模型不认它，所以不开 fallback
    assert llm.claude_params("claude-sonnet-5-5", "off") == {
        "thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}}
    opus = llm.claude_params("claude-opus-5-5", "max")
    assert opus["thinking"] == {"type": "adaptive"} and opus["output_config"] == {"effort": "max"}
    assert opus["fallbacks"] == "default" and opus["betas"] == ["server-side-fallback-2026-07-01"]
    assert "fallbacks" not in llm.claude_params("claude-haiku-5-5", "high")
    assert llm.claude_params("claude-fable-5-2", "high")["fallbacks"] == "default"


class FakeClient:
    def __init__(self, content):
        self.calls, self.options = [], []
        self.content = content
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse, create=self._create))
        self.messages = SimpleNamespace(create=self._create)

    def with_options(self, **kw):
        self.options.append(kw)
        return self

    def _parse(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=AssistantResult(reply="好的"),
                               content=[], model=kw["model"], usage=None)

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason="tool_use", content=self.content, model=kw["model"], usage=None)


def test_assistant_uses_chosen_claude_model_and_effort(monkeypatch):
    fake = FakeClient([])
    monkeypatch.setattr(llm, "_require_client", lambda p: fake)
    ai_models.save("assistant", "claude-fable-5-2", "max")
    data, model = llm.structured("sys", "hi", AssistantResult)
    call = fake.calls[-1]
    assert data.reply == "好的" and model == "claude-fable-5-2"
    assert call["thinking"] == {"type": "adaptive"} and call["output_config"] == {"effort": "max"}
    assert call["max_tokens"] == 32_000 and fake.options[-1]["timeout"].read == 240.0  # 想得多，给足 token 和时间
    ai_models.save("assistant", "claude-haiku-5-5", "off")
    llm.structured("sys", "hi", AssistantResult)
    assert fake.calls[-1]["thinking"] == {"type": "disabled"} and fake.calls[-1]["max_tokens"] == 16_000


def test_deepseek_thinking_lets_it_call_the_tool_itself(monkeypatch):
    block = SimpleNamespace(type="tool_use", name="respond", input={"reply": "好的"})
    fake = FakeClient([SimpleNamespace(type="thinking", thinking="…"), block])
    monkeypatch.setattr(llm, "_require_client", lambda p: fake)
    ai_models.save("assistant", "deepseek-flash", "high")
    data, _ = llm.structured("sys", "hi", AssistantResult)
    call = fake.calls[-1]
    assert data.reply == "好的"
    # 思考模式下指定工具会 400，只能 auto
    assert call["tool_choice"] == {"type": "auto"} and call["thinking"] == {"type": "adaptive"}
    assert call["output_config"] == {"effort": "high"}
    ai_models.save("assistant", "deepseek-flash", "off")
    llm.structured("sys", "hi", AssistantResult)
    assert fake.calls[-1]["tool_choice"] == {"type": "tool", "name": "respond"}
    assert fake.calls[-1]["thinking"] == {"type": "disabled"} and "output_config" not in fake.calls[-1]


def test_offline_kit_always_uses_deepseek():
    ai_models.save("assistant", "claude-opus-5-5", "high")
    assert offline.model() == "deepseek-flash"
    ai_models.save("assistant", "deepseek-v4-pro", "max")
    assert offline.model() == "deepseek-v4-pro"


def test_research_and_receipt_follow_their_own_choice(monkeypatch):
    from app import receipts, research

    fake = FakeClient([SimpleNamespace(type="text", text="今天晴。", citations=None)])
    monkeypatch.setattr(llm, "_client", lambda key, base: fake)
    db.set_setting("anthropic_api_key", "sk-ant-test")
    ai_models.save("research", "claude-opus-5-5", "xhigh")
    answer, info = research.ask("天气", "查天气")
    call = fake.calls[-1]
    assert call["model"] == "claude-opus-5-5" and call["output_config"] == {"effort": "xhigh"}
    assert call["max_tokens"] == research.MAX_TOKENS_DEEP and info["model"] == "claude-opus-5-5"

    reading = receipts.ReceiptReading(store="Tesco", purchased_on=None, items=[], skipped=[], unclear=[])
    fake._parse = lambda **kw: fake.calls.append(kw) or SimpleNamespace(
        stop_reason="end_turn", parsed_output=reading, content=[], model=kw["model"], usage=None)
    fake.beta.messages.parse = fake._parse
    monkeypatch.setattr(receipts, "prepare_photo", lambda b: b)
    ai_models.save("receipt", "claude-haiku-5-5", "off")
    _, info = receipts.read([b"jpeg"])
    call = fake.calls[-1]
    assert call["model"] == "claude-haiku-5-5" and call["thinking"] == {"type": "disabled"}
    assert info["effort"] == "off" and "fallbacks" not in call


def test_options_for_the_ui():
    opts = {o["key"]: o for o in ai_models.options()}
    assert opts["assistant"]["label"] == "语音 / 文字指令"
    assert [e["label"] for e in opts["assistant"]["efforts"]["deepseek-flash"]] == ["不思考", "low", "high", "max"]
    assert all(m["value"].startswith("claude-") for m in opts["receipt"]["models"])
    assert "voice" not in opts  # 语音固定 DeepSeek，不在这里选
