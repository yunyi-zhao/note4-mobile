"""工作版发布用的公共部分：要带哪些文件、固件检查。build_work_exe.py（Windows 安装程序）和
publish_github.py（GitHub 仓库，Ubuntu 用）都用它。

带的是：server/ 里的 app、assets、启动脚本、依赖清单，以及通用固件（server/bundled_firmware/，后端启动时自动推给设备）。
不带 data/（数据库、key）、测试和家里用的控制台。

固件必须是通用固件（idf.py -B build-generic -DNOTE4_GENERIC=1 build）：家里那份编译时写进了家里的 Wi-Fi
密码和设备令牌，带出门不合适——检查到这些字样就拒绝。
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from pathlib import Path

SERVER = Path(__file__).resolve().parent
DIST = SERVER.parent / "dist"
INSTALLER = SERVER / "installer"
FIRMWARE_DIR = Path(r"C:\dev\note4\fridge-firmware")
DEFAULT_FW = FIRMWARE_DIR / "build-generic" / "note4_fridge.bin"
SERVER_FILES = ["run_server.py", "hook_post.py", "requirements-server.txt", "install_agent_sdk.ps1"]
SERVER_DIRS = ["app", "assets"]
SKIP_PARTS = {"__pycache__", ".pytest_cache"}


def server_files() -> Iterator[tuple[Path, str]]:
    """(源文件, server/ 下的相对路径)。"""
    for name in SERVER_FILES:
        yield SERVER / name, name
    for d in SERVER_DIRS:
        for f in sorted((SERVER / d).rglob("*")):
            if f.is_file() and not SKIP_PARTS & set(f.parts):
                yield f, f.relative_to(SERVER).as_posix()


def home_secrets() -> list[bytes]:
    """家里那份固件里会有的字样：mDNS 名，以及 fridge_config_local.h 里的 Wi-Fi 名、密码和令牌（只拿来比对，不输出）。"""
    found = [b"note4-fridge\x00"]  # 编译进去的 mDNS 名（字符串以 NUL 结尾；DHCP 主机名 note4-fridge-device 不算）
    header = FIRMWARE_DIR / "main" / "fridge_config_local.h"
    if header.is_file():
        text = header.read_text(encoding="utf-8", errors="replace")
        for key in ("FRIDGE_WIFI_SSID", "FRIDGE_WIFI_PASSWORD", "FRIDGE_DEVICE_TOKEN"):
            m = re.search(rf'#define\s+{key}\s+"([^"]+)"', text)
            if m and len(m.group(1)) >= 4:
                found.append(m.group(1).encode())
    return found


def check_firmware(data: bytes) -> str:
    """是本项目的通用固件就返回版本号，否则退出。"""
    sys.path.insert(0, str(SERVER))
    from app import ota

    img = ota.parse(data)
    if img.project != ota.PROJECT_NAME or not ota.VERSION_RE.match(img.version):
        raise SystemExit(f"不是本项目的固件（{img.project} {img.version}）")
    if any(s in data for s in home_secrets()):
        raise SystemExit("这是家里那份固件（编译进了家里的 Wi-Fi / 令牌），不能发出去。"
                         "用 idf.py -B build-generic -DNOTE4_GENERIC=1 build 编译通用固件")
    return img.version
