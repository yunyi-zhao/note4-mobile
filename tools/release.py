"""NOTE4 移动工作助手的发布工具（GitHub 公开仓库 yunyi-zhao/note4-mobile）。

  python tools/release.py check                 # 泄露检查：仓库里的文件
  python tools/release.py bundle [--firmware X] # 把编译好的通用固件放进 server/bundled_firmware（要提交进仓库，Ubuntu 安装用）
  python tools/release.py exe                   # 打 Windows 安装程序 → dist/（同 tools/build_exe.py）
  python tools/release.py publish [--notes ...] # 检查 → 推送 main → 发 Release（附 NOTE4MobileSetup.exe，代码比 exe 新就重打）

推送和发 Release 是对外的操作：等用户说了再运行 publish。提交说明里不加 Claude 的共同作者行（publish 会检查）。
仓库第一次推送时用 gh 建仓库（2026-12-14 起是公开的：有链接的人都能看、下载 Release）。
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package as pk  # noqa: E402

REMOTE = "yunyi-zhao/note4-mobile"
EXE_NAME = "NOTE4MobileSetup.exe"
STAGE = Path(r"C:\dev\note4\mobile-exe") / "release"


def run(args: list[str], check_rc: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check_rc and r.returncode != 0:
        raise SystemExit(f"失败：{' '.join(args)}\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r


def git(*args: str, check_rc: bool = True) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(pk.REPO), *args], check_rc)


def check() -> None:
    bad = pk.leak_check(pk.repo_files())
    if bad:
        raise SystemExit("不能发出去：\n  " + "\n  ".join(bad))
    print(f"泄露检查通过（{len(pk.repo_files())} 个文件）")


def bundle(fw_path: Path) -> str:
    if not fw_path.is_file():
        raise SystemExit(f"找不到固件 {fw_path}：先运行 tools\\build_firmware.ps1")
    data = fw_path.read_bytes()
    version = pk.check_firmware(data)
    pk.BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    for old in pk.BUNDLE_DIR.glob("*.bin"):
        old.unlink()
    (pk.BUNDLE_DIR / f"note4-mobile-{version}.bin").write_bytes(data)
    print(f"固件 {version} → {pk.BUNDLE_DIR}")
    return version


def _newest_source() -> float:
    paths = [src for src, _ in pk.server_files()] + list((pk.INSTALLER / "exe").iterdir())
    return max(p.stat().st_mtime for p in paths)


def ensure_exe() -> Path:
    fw = pk.bundled_firmware()
    if fw is None:
        raise SystemExit("server/bundled_firmware 里没有固件：先运行 tools\\release.py bundle")
    version = pk.check_firmware(fw.read_bytes())
    exe = pk.DIST / f"NOTE4MobileSetup-{version}.exe"
    if not exe.is_file() or exe.stat().st_mtime < _newest_source():
        print("代码比安装程序新，重新打 exe …")
        import build_exe

        exe = build_exe.build()
    return exe


def _trailer_free() -> None:
    log = git("log", "--format=%B", "main").stdout
    if re.search(r"(?im)^\s*(co-authored-by:\s*claude|claude-session:)", log):
        raise SystemExit("提交说明里有 Claude 的共同作者 / 会话行：先改掉（GitHub 会把它列进贡献者）")


def ensure_remote() -> None:
    if git("remote", "get-url", "origin", check_rc=False).returncode == 0:
        return
    exists = run(["gh", "repo", "view", REMOTE, "--json", "visibility", "-q", ".visibility"], check_rc=False)
    if exists.returncode != 0:
        run(["gh", "repo", "create", REMOTE, "--public", "--description", "NOTE4 移动工作助手（双系统笔记本）"])
        print(f"已建公开仓库 https://github.com/{REMOTE}")
    git("remote", "add", "origin", f"https://github.com/{REMOTE}.git")


def publish(notes: str) -> None:
    if git("status", "--porcelain").stdout.strip():
        raise SystemExit("还有没提交的改动：先提交")
    check()
    _trailer_free()
    exe = ensure_exe()
    ensure_remote()
    git("push", "-q", "-u", "origin", "main")
    print(f"已推送 https://github.com/{REMOTE}")
    STAGE.mkdir(parents=True, exist_ok=True)
    asset = STAGE / EXE_NAME
    shutil.copy2(exe, asset)
    version = pk.check_firmware(pk.bundled_firmware().read_bytes())
    tag = time.strftime("v%Y.%m.%d-%H%M")
    digest = hashlib.sha256(asset.read_bytes()).hexdigest()
    body = (f"**Windows**：下载 `{EXE_NAME}` 双击安装（自带 Python，装的时候不用联网；没有签名，"
            "Windows 提示“已保护你的电脑”时点“更多信息 → 仍要运行”）。\n\n"
            f"安装包的 SHA-256：`{digest}`（只从这个页面下载；别人转发的 exe 先在 PowerShell 里 "
            f"`Get-FileHash {EXE_NAME}` 对一下）\n\n"
            "**Ubuntu**：`git clone` 这个仓库后运行 `./install.sh`，数据文件夹选和 Windows 同一个，见 README。\n\n"
            f"带的设备固件：{version}（后端启动后自动推给设备）。")
    if notes:
        body = notes.strip() + "\n\n" + body
    run(["gh", "release", "create", tag, str(asset), "--repo", REMOTE, "--target", "main",
         "--title", f"NOTE4 移动工作助手 {tag[1:]}", "--notes", body])
    print(f"已发布 https://github.com/{REMOTE}/releases/tag/{tag}（{asset.stat().st_size / 1048576:.1f} MB）")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("check", "bundle", "exe", "publish"))
    ap.add_argument("--firmware", type=Path, default=pk.DEFAULT_FW)
    ap.add_argument("--notes", default="", help="Release 说明（写在最前面）")
    args = ap.parse_args()
    if args.action == "check":
        check()
    elif args.action == "bundle":
        bundle(args.firmware)
    elif args.action == "exe":
        print(ensure_exe())
    else:
        publish(args.notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
