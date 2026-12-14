"""移动工作助手的双系统部分：共用数据文件夹、按系统分开的设置、换系统后的会话清理、两边一样的字库。"""

import os
import time

import pytest

import run_server
from app import claude_launch, claude_watch, db, offline, product, render


@pytest.fixture
def work(monkeypatch):
    monkeypatch.setenv("FRIDGE_PROFILE", "work")
    db.apply_profile_env()
    yield


# ---------------------------------------------------------------- 数据文件夹

def test_init_data_dir_creates_folder_and_marker(tmp_path):
    folder = tmp_path / "NOTE4Mobile"
    assert run_server.init_data_dir(folder) is None
    assert (folder / product.DATA_MARKER).is_file()
    assert run_server.check_data_dir(folder, wait_s=0) is None
    assert run_server.init_data_dir(folder) is None  # 再装一次也行


def test_missing_marker_is_refused(tmp_path):
    """分区没挂上时挂载点是个空文件夹：不能在那里新建数据库。"""
    empty_mount_point = tmp_path / "win"
    empty_mount_point.mkdir()
    why = run_server.check_data_dir(empty_mount_point, wait_s=0)
    assert why and product.DATA_MARKER in why
    assert "找不到" in run_server.check_data_dir(tmp_path / "nope", wait_s=0)
    assert not any(empty_mount_point.iterdir())


def test_marker_appearing_late_is_waited_for(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    calls = []

    def fake_sleep(_s):
        calls.append(1)
        (folder / product.DATA_MARKER).write_text("x")  # 分区挂上了

    monkeypatch.setattr(run_server.time, "sleep", fake_sleep)
    assert run_server.check_data_dir(folder, wait_s=60) is None
    assert calls


def test_unwritable_folder_is_explained(tmp_path, monkeypatch):
    run_server.init_data_dir(tmp_path)

    def deny(self, data):
        raise PermissionError(30, "Read-only file system")

    monkeypatch.setattr(run_server.Path, "write_bytes", deny)
    why = run_server.check_data_dir(tmp_path, wait_s=0)
    assert why and "Read-only" in why


@pytest.fixture
def isolated_env(monkeypatch):
    """main() 会改环境变量和当前目录：测试完都要还原，别影响别的测试。"""
    for k in ("FRIDGE_PORT", "FRIDGE_PROFILE", "FRIDGE_LOG_FILE", "NOTE4_DATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(run_server.ROOT)
    yield


def test_main_uses_database_in_data_folder(tmp_path, monkeypatch, isolated_env):
    run_server.init_data_dir(tmp_path)
    seen = {}
    monkeypatch.setattr(run_server, "_port_busy", lambda port: True)  # 不真的起服务器
    monkeypatch.setattr(run_server.sys, "argv", ["run_server.py", "--data", str(tmp_path), "--port", "8799"])
    monkeypatch.delenv("FRIDGE_DB", raising=False)
    assert run_server.main() == 0
    seen["db"] = os.environ["FRIDGE_DB"]
    assert seen["db"] == str(tmp_path / product.DB_NAME)
    assert os.environ["FRIDGE_PORT"] == "8799"


def test_main_refuses_folder_without_marker(tmp_path, monkeypatch, isolated_env):
    real = run_server.check_data_dir
    monkeypatch.setattr(run_server, "check_data_dir", lambda f: real(f, wait_s=0))
    monkeypatch.setattr(run_server, "_port_busy", lambda port: pytest.fail("must not get this far"))
    monkeypatch.setattr(run_server.sys, "argv", ["run_server.py", "--data", str(tmp_path / "x")])
    before = os.environ["FRIDGE_DB"]
    assert run_server.main() == run_server.EXIT_NO_DATA
    assert os.environ["FRIDGE_DB"] == before


# ---------------------------------------------------------------- 按系统分开的设置

def test_os_specific_setting_falls_back_to_shared_value():
    db.set_setting("claude_projects_dir", "C:/old")  # 老数据（没分开存过）
    assert db.get_os_setting("claude_projects_dir") == "C:/old"
    db.set_os_setting("claude_projects_dir", "C:/Users/me/Projects")
    assert db.get_os_setting("claude_projects_dir") == "C:/Users/me/Projects"
    other = "posix" if os.name == "nt" else "nt"
    db.set_setting(db.os_key("claude_projects_dir", other), "/home/me/projects")
    assert db.get_os_setting("claude_projects_dir") == "C:/Users/me/Projects"  # 另一个系统的不影响这边


def test_settings_page_saves_projects_dir_for_this_os_only(client, tmp_path, work):
    folder = tmp_path / "Projects"
    (folder / "alpha").mkdir(parents=True)
    other_key = db.os_key("claude_projects_dir", "posix" if os.name == "nt" else "nt")
    db.set_setting(other_key, "/home/me/projects")
    r = client.post("/settings/ai", data={"claude_projects_dir": str(folder), "claude_launch_enabled": "1"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert db.get_setting(db.os_key("claude_projects_dir")) == str(folder)
    assert db.get_setting(other_key) == "/home/me/projects"
    assert claude_launch.projects() == ["alpha"]
    html = client.get("/settings").text
    assert str(folder) in html and ("Windows 上的" in html or "Ubuntu 上的" in html)


# ---------------------------------------------------------------- 换系统 / 重启后的会话

def test_sessions_from_before_boot_are_forgotten():
    now = time.time()
    claude_watch.handle({"session_id": "old", "cwd": "C:/w/alpha"}, "UserPromptSubmit")
    claude_watch.handle({"session_id": "new", "cwd": "/home/me/beta"}, "UserPromptSubmit")
    with db.connect() as conn:
        conn.execute("UPDATE claude_sessions SET updated_at = ? WHERE id = 'old'", (now - 3600,))
    assert claude_watch.forget_before_boot(boot=now - 600) == 1
    assert [s.id for s in claude_watch.sessions(include_hidden=True)] == ["new"]


def test_boot_time_is_in_the_past():
    t = claude_watch.boot_time()
    assert t is not None and t < time.time()


# ---------------------------------------------------------------- 字库两个系统共用

def test_font_pack_name_does_not_depend_on_font_file(monkeypatch):
    monkeypatch.setattr(render, "font_path", lambda kind: f"C:/Windows/Fonts/{kind}.ttc")
    k1 = offline._font_key()
    monkeypatch.setattr(render, "font_path", lambda kind: f"/usr/share/fonts/noto/{kind}.ttc")
    assert offline._font_key() == k1


def test_font_pack_without_cjk_font_is_not_saved(monkeypatch):
    monkeypatch.setattr(offline, "_font_cache", None)
    monkeypatch.setattr(offline, "build_font_pack", lambda: b"NFP1fake")
    monkeypatch.setattr(render, "font_path", lambda kind: None)
    assert offline.font_pack() == b"NFP1fake"
    assert not offline._font_file(offline._font_key()).exists()
    monkeypatch.setattr(offline, "_font_cache", None)
    monkeypatch.setattr(render, "font_path", lambda kind: "/usr/share/fonts/x.ttc")
    offline.font_pack()
    assert offline._font_file(offline._font_key()).read_bytes() == b"NFP1fake"
