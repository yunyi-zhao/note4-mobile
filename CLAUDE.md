# NOTE4 移动工作助手（开发说明）

独立项目：一台 NOTE4（`note4-6ac32c`，开发电脑上插 COM4）跟着一台**双系统笔记本**（Windows + Ubuntu）走，
显示笔记本上 Claude Code 的状态、工作计划、提醒和备忘。2026-12-14 从墨水屏助手的工作版复制代码起步，之后各自独立：
**不要动**墨水屏助手（`Desktop\My Projects\墨水屏`）、它的工作版公开仓库 yunyi-zhao/note4-work 和那边已经发的 Release，
也不要动开发电脑上 8780 端口的家用版后端和家里那台设备 `note4-6ac124`。

## 结构

| 位置 | 内容 |
|---|---|
| `server/` | 后端（FastAPI + SQLite），`run_server.py` 是入口。`app/product.py` 是名字、端口（8781）、数据文件夹约定 |
| `firmware/` | 设备固件（ESP-IDF v5.5.6），只编译通用固件。见 `firmware/README.md` |
| `installer/exe/` | Windows 安装程序里的 `setup.ps1` / `uninstall.ps1`（IExpress 自解压 exe） |
| `install.sh` `uninstall.sh` | Ubuntu 安装 / 卸载（`git clone` 后运行） |
| `tools/` | `build_firmware.ps1`（编译固件）、`release.py`（放固件进安装包、泄露检查、推送和发 Release）、`build_exe.py`、`package.py` |

## 双系统怎么做的

- 数据文件夹两个系统共用（一般在 Windows 的 NTFS 分区上）：`run_server.py --data <文件夹>`，数据库是里面的 `note4.db`。
  文件夹里必须有标记文件 `.note4-data`（安装脚本用 `run_server.py --init-data` 放），没有就等最多 2 分钟再退出（代码 2），
  绝不在没挂上的空挂载点上建库；写不进去（Windows 快速启动 / 休眠导致只读挂载）也退出。日志在安装目录的 `logs/`。
- 配对密钥（`device_token`）和 mDNS 名（`note4m-xxxxxx`，第一次用时随机起，`netinfo.mdns_host`）都在共用的数据库里，
  所以设备配对一次，两个系统都认。
- 路径类设置按系统分开存：`db.get_os_setting` / `set_os_setting`（`claude_projects_dir@nt` / `@posix`，`public_host` 同理）。
- 后端启动时删掉这次开机以前的 Claude Code 会话（`claude_watch.forget_before_boot`）：换系统后不显示另一个系统的会话。
- 离线字库的文件名不看字体文件（`offline._font_key`），两个系统共用一份，换系统时设备不重新下载。
- Windows 安装时关快速启动（HKLM `HiberbootEnabled=0`，和防火墙一起要一次管理员确认）；Ubuntu `install.sh` 把 NTFS 分区写进
  `/etc/fstab`（先问、先备份；测试时用 `NOTE4_FSTAB` / `NOTE4_MNT_ROOT` 换成临时位置）。

## 规矩

- 测试只用 mock：`server\.venv\Scripts\python -m pytest`（在 `server/` 里运行）。没有用户同意不调用真实的 Claude / DeepSeek API。
- 刷机（`flash` / `erase-flash` / `write_flash`）和无线推送固件之前必须先征得用户同意。注意：后端启动时会把
  `server/bundled_firmware` 里更新的固件自动推给**配对着它的**设备，所以在开发电脑上用真设备配对测试前也要先问。
- `idf.py` 只在 PowerShell 里跑（用 `tools\build_firmware.ps1`，它会去掉 Git Bash 的 MSYSTEM 等变量）。
- 不要在开发电脑上真装（会换掉这台电脑的 Claude Code 钩子、改快速启动）。测 Windows 安装程序：exe `/T:<目录> /C` 解压，
  设 `CLAUDE_CONFIG_DIR=<临时目录>`，`setup.ps1 -Dest <临时> -Data <临时> -Port 8792 -KeepFastStartup -NoFirewall
  -NoAutostart -NoRegister -NoBrowser`，再 `uninstall.ps1 -RemoveData -Quiet`。测 Ubuntu：在 WSL 里假 HOME + 假的
  lsblk / findmnt / sudo / systemctl（2026-12-14 这样测过一整圈）。
- 推送、发 Release 是对外的操作，等用户明确说了再做：`server\.venv\Scripts\python tools\release.py publish`
  （先泄露检查；第一次推送时建成**私有**仓库 yunyi-zhao/note4-mobile）。提交用 GitHub 的 noreply 邮箱，
  提交说明里不加 Co-Authored-By / Claude-Session 行。
- 仓库里不能出现开发电脑的用户目录、key、令牌、家里的 Wi-Fi（`release.py check` 会查）。
