# NOTE4 移动工作助手

一台 NOTE4 黑白墨水屏跟着你的**双系统笔记本**走，显示笔记本上 **Claude Code 的工作状态**，外加工作计划、提醒事项和备忘录；
网页上还能拍小票记冰箱库存。

- 笔记本的 **Windows 和 Ubuntu 都装**，两边共用一份数据（放在 Windows 的 NTFS 分区上，Ubuntu 挂载它）。
  开哪个系统，设备就连哪个系统里的后端；在 Windows 里加的提醒，切到 Ubuntu 照样在。
- 设备用 USB 线**配对一次**就行（配对密钥和设备找电脑用的名字都存在共用的数据里，两个系统一样）。
- 设备走局域网连笔记本：在家连家里的 Wi-Fi，带去公司连公司的 Wi-Fi（最多记 4 个）。
- 笔记本关机或者正在切换系统时，设备自己连 DeepSeek 照常听说，开机后把离线时说的话补上。

## 安装

先装 Windows，再装 Ubuntu（反过来也行，第二个装的选同一个数据文件夹就好）。

### Windows

从 [Releases](https://github.com/yunyi-zhao/note4-mobile/releases) 下载最新的 **NOTE4MobileSetup.exe**（约 40 MB，私有仓库要先登录 GitHub），双击安装。

- 安装包是一个文件，自带 Python 和依赖，装的时候不用联网。
- 没有数字签名：Windows 提示“已保护你的电脑”时，点“更多信息 → 仍要运行”。
- 会问**数据文件夹**放哪：默认是非系统 NTFS 分区（D: 之类）上的 `NOTE4Mobile`，没有的话是 `C:\NOTE4Mobile`。
  这个文件夹 Windows 和 Ubuntu 共用。
- 会弹一次管理员确认：加防火墙规则（端口 8781 和 mDNS，只放行同一局域网），并**关掉 Windows 的“快速启动”**。
  快速启动开着的话 Windows“关机”其实是休眠，Ubuntu 只能只读挂载这个分区，后端就起不来。
  同样的原因，**要切到 Ubuntu 时用“关机”或“重启”，别用“休眠”**。
- 程序装到 `%LOCALAPPDATA%\NOTE4Mobile`，登录后自动在后台运行；开始菜单和桌面上有“NOTE4 移动工作助手”。
- 升级：下载新的 exe 再装一次（沿用上次的数据文件夹）。卸载：“设置 > 应用”里找“NOTE4 移动工作助手”，
  它会问要不要连数据一起删（Ubuntu 那边也在用这份数据，一般留着）。

### Ubuntu

```bash
sudo apt install -y git
gh auth login            # 或者用你自己的 GitHub 登录方式：这是私有仓库
git clone https://github.com/yunyi-zhao/note4-mobile.git
cd note4-mobile
./install.sh
```

- 会列出找到的 NTFS 分区，选 Windows 那个数据文件夹所在的分区（装过 Windows 版的会标出来）。分区还没写进
  `/etc/fstab` 的话，问过你以后写进去，开机自动挂到 `/mnt/<卷标>`（原文件先备份成 `/etc/fstab.note4-backup`）：
  后端登录后就要用数据，等文件管理器点开再挂就晚了。也可以自己挂好再 `./install.sh --data <文件夹> --no-fstab`。
- 用 [uv](https://astral.sh/uv) 建 Python 3.12 环境、装依赖，这一步要联网。
- 没有中文字体会装 `fonts-noto-cjk`，还会把你加进 `dialout` 组（USB 配对要用，**注销重新登录后生效**）。
- 装到 `~/.local/share/note4-mobile`，作为 systemd 用户服务 `note4-mobile` 运行。看状态用
  `systemctl --user status note4-mobile`，看日志用 `journalctl --user -u note4-mobile`。
- 升级：`git pull && ./install.sh`（沿用上次的数据文件夹）。卸载：`./uninstall.sh`，加 `--remove-data` 连数据一起删。
- 挂不上分区、或者后端日志说数据文件夹“写不进去”：多半是 Windows 没有完全关机。回 Windows 确认快速启动关了，再用“关机”。

两边都会往各自的 `~/.claude/settings.json` 加 Claude Code 状态钩子（只加我们那几条，原文件先备份成
`settings.json.note4-backup`；卸载时也只去掉这几条）。

## 第一次用

1. 打开 http://127.0.0.1:8781 →“设置”：填 AI 的 key（Claude 或 DeepSeek）、DeepSeek 语音的 key 和天气地点。
   “AI 和语音”最上面的表里，每件事（语音 / 文字指令、联网查询、读小票、小票网站核对）各自选模型和思考力度。
   key 存在共用的数据里，在一个系统里填了，另一个系统也有。
2. 想用语音开 Claude Code，还要填“项目文件夹”。**这一项 Windows 和 Ubuntu 各填各的**（路径不一样），“对外地址”也是。
3. 用 USB 线把设备插到笔记本上 →“配对设备”页 → 确认 Wi-Fi 名称（默认是笔记本现在连的）→ 点“配对”。
   密码不填，就用笔记本存的那个 Wi-Fi 的密码。设备重启，连上后页面显示“✓ 已经连上”，就可以拔线了。
   **只在一个系统里配对一次**，另一个系统不用再配。
4. 换地方（比如带去公司）：再插上 USB 配一次，填公司的 Wi-Fi。设备最多记 4 个 Wi-Fi，哪个在就连哪个。
   笔记本换了 IP 也没关系，设备按 `note4m-xxxxxx.local` 找它。

设备要先刷过 NOTE4 通用固件（只刷一次）。之后的新固件跟着安装包走，后端启动后自动推给设备，设备下次同步时自己更新。
设备没配对时屏幕上显示 “PAIR WITH A COMPUTER”。

## 设备上的页面

▲▼ 翻页：

| 页面 | 内容 |
|---|---|
| 首页 | 大时钟、天气、今天的安排，以及 Claude Code 现在的状态（几个在干活、几个等你确认） |
| Claude Code | 笔记本上各个 Claude Code 会话：在干活 / 等你确认 / 做完了，有像素小 Claude 动画。等你确认超过 20 秒、或者全部做完时“叮咚”并朗读。换系统（重启）后上一个系统里的会话自动清掉 |
| 工作计划 | 上半屏是今天按时间排的安排（下一件反白），下半屏是接下来几天，每天一行 |
| 待办 | 所有提醒事项。到点响铃：圆键完成、▼ 稍后、▲ 关闭。没人按键的话过 5 分钟再响，一共最多响 3 次 |
| 备忘录 | 记下来的东西 |

按住圆键说话，比如：

- “今天下午两点和导师开会”“明天上午写周报”“这周五前交论文”
- “记一下，服务器密码在 1Password 的 work 库里”
- “今天还有什么安排”
- “去 xx 项目里把登录页修一下”：在笔记本上开一个新的 Claude Code 会话（要先在设置里填这个系统的项目文件夹）

## 拍小票入库（可选）

网页的“冰箱”页上传超市小票照片，Claude 读小票、把要冷藏 / 冷冻的东西加进库存、估保质期，整张小票可以撤销。
要在“设置”里填 Anthropic API key。读完以后还可以用笔记本的 Chrome 去超市网站核对（Sainsbury's 实测过）：要先在终端里
装 Claude Agent SDK、用 claude.ai 账号 `/login`、Chrome 装 Claude 扩展：

- Windows（PowerShell）：`& "$env:LOCALAPPDATA\NOTE4Mobile\server\install_agent_sdk.ps1"`
- Ubuntu：
  ```bash
  S=~/.local/share/note4-mobile/server
  uv pip install --python $S/.venv/bin/python -c <(sed 's/\[[^]]*\]//' $S/requirements-server.txt) claude-agent-sdk==0.2.193
  systemctl --user restart note4-mobile
  ```

## 要注意

- 设备只支持 2.4 GHz Wi-Fi，不支持要输入用户名的企业 Wi-Fi（WPA2-Enterprise）。
  公司 Wi-Fi 不让设备之间互相访问（客户端隔离）时，设备连不上笔记本，可以改用手机热点。
- 笔记本关机、睡眠或者正在切换系统时，设备照常能用（直连 DeepSeek），翻页看的是最后一次在线时的页面，页脚写着“电脑离线”。
  为此 DeepSeek key 会存进设备（没加密），可以在“设置”里给设备单独填一个限额的 key，或者把这个功能关掉。
- 两个系统画出来的屏幕字体略有不同（Windows 用微软雅黑，Ubuntu 用 Noto Sans CJK）。
- 局域网里的手机想打开网页，用设置页里的“手机访问地址”（带令牌）。
- Ubuntu 开着 ufw 防火墙的话，要放行端口：`sudo ufw allow from 192.168.0.0/16 to any port 8781 proto tcp`（按你的局域网网段改）。
