"""语音开 Claude Code 会话：项目名校验、启动参数、谁能开。真的启动进程的地方都换成假的。"""
import pytest

from app import assistant, claude_launch, db, llm, voice
from app.assistant import AssistantResult
from app.claude_launch import ClaudeTaskOp


@pytest.fixture
def projects(tmp_path, monkeypatch):
    root = tmp_path / "My Projects"
    for name in ("cv-studio", "墨水屏", "discord_chat_bot", ".git"):
        (root / name).mkdir(parents=True)
    (root / "notes.txt").write_text("x", encoding="utf-8")
    db.set_setting("claude_projects_dir", str(root))
    calls = []

    class FakePopen:
        def __init__(self, args, **kw):
            calls.append({"args": args, **kw})

    monkeypatch.setattr(claude_launch, "claude_exe", lambda: r"C:\fake\claude.exe")
    monkeypatch.setattr(claude_launch.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(claude_launch.os, "name", "nt")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "outer")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "keep-me")
    claude_launch._recent.clear()
    return root, calls


def _ai(monkeypatch, **fields):
    seen = {}

    def fake(system, user, schema):
        seen["user"] = user
        return AssistantResult(**fields), "fake-model"

    monkeypatch.setattr(llm, "structured", fake)
    return seen


def test_lists_only_project_folders(projects):
    root, _ = projects
    assert claude_launch.projects() == ["cv-studio", "discord_chat_bot", "墨水屏"]
    assert claude_launch.resolve("CV Studio") == "cv-studio"
    assert claude_launch.resolve("discord chat bot") == "discord_chat_bot"
    assert claude_launch.resolve("..") is None


def test_voice_command_opens_claude_in_project(projects, monkeypatch):
    root, calls = projects
    seen = _ai(monkeypatch, reply="好的，在 cv-studio 里开了 Claude Code。",
               claude_task=ClaudeTaskOp(project="cv studio", task="把上传按钮点了没反应的问题修好 & 加个测试"))
    out = voice.run_text("去 my projects 里的 cv studio 项目修一下上传按钮", device_id="dev", allow_claude=True)
    assert "cv-studio" in seen["user"] and "墨水屏" in seen["user"]  # AI 看得到项目列表
    assert len(calls) == 1
    c = calls[0]
    assert c["cwd"] == str(root / "cv-studio")
    assert c["args"][0] == r"C:\fake\claude.exe" and c["args"][-1] == "把上传按钮点了没反应的问题修好 & 加个测试"
    assert "--name" in c["args"] and "--append-system-prompt" in c["args"]
    assert "去 my projects 里的 cv studio 项目修一下上传按钮" in c["args"][c["args"].index("--append-system-prompt") + 1]
    assert "-p" not in c["args"] and "--print" not in c["args"]  # 交互式会话，不是无头模式
    assert "CLAUDECODE" not in c["env"] and "CLAUDE_CODE_SESSION_ID" not in c["env"]
    assert c["env"]["CLAUDE_CODE_USE_BEDROCK"] == "keep-me"
    assert out.show == "claude" and any("cv-studio" in ch for ch in out.changes)
    assert not out.error and out.research_id is None


def test_unknown_project_is_not_launched(projects, monkeypatch):
    _, calls = projects
    _ai(monkeypatch, reply="好的，开了。", claude_task=ClaudeTaskOp(project="不存在的项目", task="写代码"))
    out = voice.run_text("去不存在的项目里写代码", allow_claude=True)
    assert calls == [] and "没找到" in out.reply and out.skipped


@pytest.mark.parametrize("name", ["..", r"..\evil", "a/b", "C:\\Windows", "con", "x" * 61, "bad."])
def test_bad_paths_are_refused(projects, name):
    _, calls = projects
    for create in (False, True):
        r = claude_launch.launch(ClaudeTaskOp(project=name, task="随便做点什么", create=create))
        assert not r.ok
    assert calls == []


def test_new_project_folder_is_created(projects):
    root, calls = projects
    r = claude_launch.launch(ClaudeTaskOp(project="plant-watering", task="做一个浇水提醒的小网页", create=True))
    assert r.ok and (root / "plant-watering").is_dir()
    assert calls[0]["cwd"] == str(root / "plant-watering")


def test_same_task_twice_opens_one_window(projects):
    _, calls = projects
    op = ClaudeTaskOp(project="墨水屏", task="--看看后端测试为什么失败")
    assert claude_launch.launch(op).ok
    assert calls[0]["args"][-1] == "看看后端测试为什么失败"  # 开头的 - 去掉，免得被当成命令行选项
    again = claude_launch.launch(op)
    assert not again.ok and "刚刚" in again.message and len(calls) == 1
    assert not claude_launch.launch(ClaudeTaskOp(project="墨水屏", task="update")).ok  # 会被当成 claude update
    assert len(calls) == 1


def test_not_allowed_from_lan_web_or_when_disabled(projects, monkeypatch):
    _, calls = projects
    seen = _ai(monkeypatch, reply="好的。", claude_task=ClaudeTaskOp(project="cv-studio", task="修 bug"))
    out = voice.run_text("去 cv-studio 修 bug", allow_claude=False)  # 默认不允许
    assert calls == [] and "不能" in out.reply and "项目文件夹" not in seen["user"]  # 不给 AI 项目列表
    db.set_setting("claude_launch_enabled", "0")
    out = voice.run_text("去 cv-studio 修 bug", allow_claude=True)
    assert calls == [] and "关掉" in out.reply


def test_web_command_from_this_pc_can_launch(projects, monkeypatch, client):
    _, calls = projects
    _ai(monkeypatch, reply="好的。", claude_task=ClaudeTaskOp(project="cv-studio", task="修 bug"))
    r = client.post("/command", data={"text": "去 cv-studio 修 bug"}, follow_redirects=False)
    assert r.status_code == 303 and len(calls) == 1


def test_settings_page_shows_launch_options(projects, client):
    root, _ = projects
    html = client.get("/settings").text
    assert "语音开 Claude Code" in html and "claude_projects_dir" in html
    r = client.post("/settings/ai", data={"claude_projects_dir": str(root / "nope"), "claude_launch_enabled": "1"},
                    follow_redirects=False)
    assert "%E4%B8%8D%E5%AD%98%E5%9C%A8" in r.headers["location"]  # “不存在”
    assert db.get_setting("claude_projects_dir") == str(root)


def test_prompt_mentions_rule():
    assert "claude_task" in assistant.SYSTEM_PROMPT
    schema = llm.inline_refs(AssistantResult.model_json_schema())
    assert "claude_task" in schema["properties"]
