# NOTE4 移动工作助手固件

ZECTRIX NOTE4（黑白墨水屏版）的固件，从墨水屏助手的通用固件复制过来（2026-12-14），之后独立维护。
设备是“瘦终端”：页面由笔记本上的后端（本仓库 `server/`）渲染成 400×300 黑白图下发；
设备负责显示、按键、录音、本地走时和按时提醒。**喇叭关着**（`main/fridge_config.h` 的 `FRIDGE_SPEAKER 0`，办公室用）：
不嘀、不放任何声音，提醒到点只亮屏、闪指示灯；下面说的“响”“嘀”“朗读”在这个项目里都没有声音。只编译通用固件（`NOTE4_GENERIC`）：Wi-Fi、后端地址和令牌
都不编译进去，在笔记本的网页“配对设备”里用 USB 写进去。下面“操作”一节里的冰箱、小程序配网是墨水屏助手家用版的说明，这里用不上。

## 操作

| 操作 | 作用 |
|---|---|
| 按住圆键说话，松开发送 | 语音指令。正在读回复（或还在取回复语音）时按住圆键，马上停下来听你说，不用等读完 |
| 单击圆键 | 回首页；读回复时点一下 = 停止朗读并返回 |
| 忙的时候按的圆键 | 刷屏、上传、等回复时按了又松开的，事后不会再当成一句话（只认处理时还按着的） |
| ▲ / ▼ | 翻页（首页 → 待办 → 冰箱 → 备忘录 → 天气，后端决定页数和顺序）；语音结果页按任意键返回 |
| 提醒到点时 | 圆键 = 完成，▼ = 稍后提醒，▲ = 关闭；计时结束按任意键关闭。提醒页显示 60 秒，指示灯一亮一灭（不出声）；没人按键的待办提醒过 5 分钟再响（`/config` 的 `alarm_repeat_s`），只在过点 `alarm_repeat_window_s` 以内再响（后端给 (最多次数 − 1) × 间隔，默认 10 分钟，也就是一共最多响 3 次）；再响之前先同步，已经在别处确认的就不响了 |
| 长按 ▼ 3 秒 | 关机（插着 USB 时改为深睡，按键唤醒） |
| 长按 ▲ 3 秒 | 配网：设备开热点，用小程序（设备 > 配网）或浏览器设置 Wi-Fi，见下面“配网”；配网时再长按 3 秒取消 |

- 电脑不在线时：照常按住说话（直连 DeepSeek），翻页看缓存的页面，提醒照样响，见下面“电脑不在线时”。
- 用电池时：无操作 60 秒后深睡。醒来时刻 = 下一分钟走时 / 下一个提醒 / 下一次同步（默认 15 分钟）/ 零点，取最早的。
  走时只局刷时钟区域、不联网；同步时才连 Wi-Fi。按圆键或 ▼ 唤醒，从深睡按住圆键唤醒，指示灯亮了就直接说话。
- 插着 USB 时：不睡眠，每 5 分钟同步一次。
- 醒来连网尽量快：直接用上次的 Wi-Fi 信道 / BSSID 和电脑地址（存在 RTC 内存里），连不上才全信道扫描、查 mDNS；
  醒着时关闭 Wi-Fi 省电模式。说完话先只确认一下服务器就上传录音，完整同步放到回复之后；
  回复先刷屏，语音随后播放（后端边等设备刷屏边合成）。上传时附带 `beep`（开机到开始录音）和 `wait`（松开到上传）毫秒数，后端记进日志。
- 页面小动画：帧头 `X-Anim: x,y,w,h,帧数,毫秒` + `X-Anim-Hash` 时，设备从 `/api/device/anim?screen=N` 取全部帧，
  醒着时循环局刷这一块（Claude 页的小人）；状态变了或按键后动 10 分钟，然后停在第 0 帧，睡前也放回第 0 帧。
  帧头 `X-Sticky: 1` 的页面不会因为没人操作自动回首页。短唤醒时 `/config` 里有 `result`（Claude 提醒 / 查询结果）就转成交互模式去显示、朗读。
- 联网查询：语音回复里带 `task` 时，设备显示“我查一下”后保持唤醒（不回首页、不睡），每 2 秒问一次
  `/api/device/task/{id}`，查好就显示结果页并朗读，最多等 90 秒；`/config` 里的 `result` 是睡着时查好的结果，醒来补取。
- 时间：每次和后端通信都校时，并写进 PCF8563（它靠电池一直走）；断电后再开机先从它读时间。
- 时钟局刷 60 次后，下次同步时整屏全刷一次清残影。

## 编译和烧录

工程必须在英文路径下编译（本仓库在 `C:\dev\note4\note4-mobile`）。在 PowerShell 里：

```powershell
.\tools\build_firmware.ps1                 # → firmware\build-generic\note4_fridge.bin，版本号 = 编译时间
server\.venv\Scripts\python tools\release.py bundle   # 放进 server\bundled_firmware，后端启动时自动推给设备
```

`build_firmware.ps1` 去掉 Git Bash 的 MSYSTEM 等变量、加载 ESP-IDF 环境（默认用墨水屏项目的 `tools\idf-env.ps1`，
环境变量 `NOTE4_IDF_ENV` 可以换），写 `version.txt` 再编译。**只编译，不刷机。** 刷机（`flash` / `erase-flash` /
`write_flash`）和无线推送都要先征得设备主人同意。用 USB 刷（设备插在 COM4 时）：

```powershell
idf.py -B build-generic -DNOTE4_GENERIC=1 -p COM4 flash
```

设备深睡时 USB 串口会消失（没配对、用电池时 60 秒后深睡，插 USB 也不会醒），先按一下圆键叫醒它。
设备上已经是支持无线更新的固件时，不用刷：配对后后端把 `server\bundled_firmware` 里更新的固件自动推过去。

### 版本号和无线更新

- 版本号 = 工程根目录 `version.txt` 里的时间戳（如 `20261129.193015`），ESP-IDF 编进 `esp_app_desc`，
  设备每个请求都用 `X-Fw` 头报给后端。控制台每次编译前自动写它；手动 `idf.py build` 前想让它算新版本，
  就自己改一下这个文件（`version.txt` 不进 git）。
- 无线更新：设备同步时 `/config` 里有 `ota`（版本、大小、SHA-256、地址）且**比自己新**（不降级），
  就在闲着时（不插 USB 要电量 ≥ 30%）下载到 PSRAM，核对工程名、版本和 SHA-256，写进另一个程序槽（`main/ota.cc`），重启。
- **签名**：`sdkconfig.defaults` 开了“只认签过名的应用”（`CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT`，RSA-3072，
  不开 Secure Boot、不烧 eFuse）。写完新固件时 `esp_ota_end` 用**正在跑的固件里的公钥**验新固件的签名，
  对不上就不装——同一个 Wi-Fi 里冒充后端的人推不了自己的固件。编译时用 `firmware/ota_signing_key.pem` 自动签名
  （私钥不进仓库，`build_firmware.ps1` 没有私钥会停下、编完会验签名）。
  - 第一个签名版本要用 USB 刷进去（之前没签名的固件里没有公钥，验不了，但也不拒收签了名的固件）。
  - 私钥丢了 = 设备再也收不了无线更新，只能 USB 刷一个用新私钥签的固件。备份好。
  - fork 这个仓库自己编译的话，自己生成一把：
    `python -m espsecure generate_signing_key --version 2 --scheme rsa3072 firmware\ota_signing_key.pem`
- 退回：开了 `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`。新固件第一次启动处于待确认，`/config` 成功后才确认；
  待确认期间不深睡，开机 5 分钟内没连上后端就主动退回旧版本（深睡醒来引导程序为了快不检查这个，只能由程序自己退）；
  启动就崩溃时由引导程序退回。同一版本最多试 3 次，记在 NVS（命名空间 `ota`）。
- 重启前后 RTC 内存不保证保留，所以有没送出的提醒确认时先不更新。

### 和电脑配对（通用固件）

- 通用固件里 Wi-Fi、服务器地址、令牌全是空的（默认端口 8781），开机就停在 “PAIR WITH A COMPUTER” 页（用电池时 60 秒后深睡，只能按键叫醒）。
- 配对信息在 NVS 命名空间 `pair`（`token` `host` `mdns` `name` `port`，`main/pair.cc`）；有它就用它，没有才用编译进来的，
  所以家里那份固件行为不变。设备醒着时（交互模式、配网模式、没配对的提示页）听 USB 串口：装 USB-Serial-JTAG 驱动、
  日志也改走驱动（没插电脑时写不出去就丢，不会卡住），一行一条命令：
  `NOTE4 HELLO` → `NOTE4 INFO {"id","fw","paired","name","host","wifi":[…]}`；
  `NOTE4 PAIR {"token","host","port","mdns","name","wifi":[{"ssid","pass"}]}` → 存好回 `NOTE4 PAIRED` 后重启；
  `NOTE4 UNPAIR` → 清掉配对（Wi-Fi 留着）回 `NOTE4 UNPAIRED` 后重启；出错回 `NOTE4 ERROR <原因>`。
  后端那边是 `app/pairing.py`（网页“配对设备”）。打开串口时先拉低 RTS 再拉低 DTR，不会把芯片复位。
- 后端回 401（令牌不对：换了电脑或后端重装过）时屏上提示 “KEY REJECTED”，插上 USB 重新配对。

### 配网

- Wi-Fi 账号按顺序试：存在 NVS 里的（命名空间 `wifi`，最多 4 个：`ssid` / `pass`、`ssid1` / `pass1` …，最近配的在前；
  手机配网和 USB 配对都往这里加，同名的替换）→ 编译进来的主 Wi-Fi → 备用 Wi-Fi
  （`FRIDGE_WIFI_EXTRA_SSIDS`，和主 Wi-Fi 同一个密码）。没连上、或者连着连着断了（路由器关了、走远了），
  同一个网络重试 2 次就换下一个，转圈试；附近根本没有的网络（扫不到、只有 5 GHz）不重试，直接换。
  一圈都连不上就提示连不上，过 30 秒再从头来一圈，一直重试。只有一个账号时和以前一样重试 8 次。
  连上的那个连同信道 / BSSID 记进 RTC 内存，下次醒来先用它（快速重连只对记下的那个网络名有效）。
  一个账号都没有时开机直接进配网。
- 开机（不是深睡醒来）连不上 Wi-Fi 时屏上提示“Hold UP 3s for Wi-Fi setup”，不会自己开热点（费电）；
  醒着时没网，状态条也会这样提示。▲ 不能唤醒深睡，先按圆键或 ▼ 叫醒再长按 ▲。
- 配网模式（`main/provision.cc`）：Wi-Fi 切到 AP+STA，热点名 `NOTE4-` + 设备 id 后 6 位大写（如 `NOTE4-6AC124`），
  WPA2，密码是每次开机随机生成的 10 个字符，只显示在屏上（以前由令牌推算，没配对的设备都一样，已改掉），最多连 2 台；
  设备地址 192.168.4.1。小程序从后端拿到同样的热点名和密码，自己连上去。进入时先扫一次附近的网络。
- 设备上的 HTTP 接口（端口 80，JSON，除了 WPA2 密码不另外验证）：

  | 接口 | 内容 |
  |---|---|
  | `GET /api/info` | `{"device_id","fw","ssid","state"}`：ssid 是进配网时设备记着的网络 |
  | `GET /api/scan` | `{"networks":[{"ssid","rssi","secure","channel"}]}`，信号强的在前，按名字去重，最多 20 个；`?refresh=1` 重新扫（2–3 秒） |
  | `POST /api/wifi` | `{"ssid","password"}`（网络名 1–32 字节，密码留空或 8–63 位）→ 202 `{"ok":true,"state":"connecting"}`，参数不对 400 `{"ok":false,"error"}`；后台去连，不等结果 |
  | `GET /api/status` | `{"state":"idle/connecting/connected/failed","ssid","ip","reason"}`，reason：`wrong_password` / `not_found` / `timeout` / `other` |
  | `GET /` | 给没有小程序的人用的网页（选网络、填密码、看结果） |

- 连上：存进 NVS，屏上显示 “WI-FI SAVED”，热点再开 15 秒（让手机读到结果）后重启。设备连上路由器时热点会跟着换到
  路由器的信道，手机可能先掉线——这时小程序改看后端：设备重启后用新网络报到（`X-Ssid` 头）就算成功。
  连不上：状态变 `failed`，屏上显示原因，热点继续开着，可以重填。
  刚无线更新、还没被后端确认的新固件配网成功时先确认它（`ota::MarkValid()`），不然重启会被引导程序退回旧版本。
- 退出：配网时再长按 ▲ 3 秒，或 10 分钟（从进入或最近一次提交算）没配好，就重启回原来的网络；一个账号都没有时改为深睡。
  配网期间不睡、不同步、不响铃。
- 每个请求带 `X-Ssid`（连着的 Wi-Fi 名，百分号编码的 UTF-8），后端据此显示设备在哪个网络上。

## 电脑不在线时（离线模式）

**NOTE4 移动工作助手不用离线模式**：后端的 `/config` 里 `"offline"` 恒为 `null`（这个版本只要语音输入、不朗读，
也不把 DeepSeek key 存进设备），设备收到后会删掉以前存的离线包。电脑不在线时设备照常走时、按时响铃（提醒页用设备上的
中文字库自己画）、翻看缓存的页面，按住说话会提示连不上。下面是固件里还留着的那部分代码怎么工作的（从墨水屏助手带过来的）：

后端（电脑）关机、睡眠或者没开时，设备不再只剩走时和响铃：

- **语音**：连不上后端就直接连 DeepSeek（HTTPS，`main/cloud.cc`）：语音识别 → AI（DeepSeek 的 Anthropic 兼容接口，强制
  `respond` 工具）→ 显示回复 → 朗读。提示词、respond 工具结构和数据快照（天气、待办、备忘、冰箱、计时）来自后端平时推过来的
  **离线包**（`main/offline.cc`，后端 `app/offline.py`）：`/config` 的 `"offline": {"v": 版本}` 变了就 `GET /api/device/offline/kit`，
  存进 storage 分区（A / B 两份轮着写）；`"offline": null` 表示设置里关掉了，设备把那块 flash 整块擦掉（连 key 一起）。
  请求体不解析，直接在 JSON 文本里替换 `{{NOW}}`（“2026-12-03 16:05（周四）”）、`{{HISTORY}}`（10 分钟内的离线对话）、
  `{{TEXT}}`（识别结果），都按 JSON 字符串转义。识别、理解用同一条 keep-alive 连接；朗读交给后台任务，接着用这条连接
  （合成的 24 kHz PCM 在设备上重采样到 16 kHz）。
- **离线时说的话**：识别结果、回复和 AI 的结构化结果存进 flash（outbox，最多约 60 KB，满了丢最早的），连上后端后
  `POST /api/device/offline/sync` 补交，后端按说话的时刻逐条执行；返回执行过的 id，设备删掉这些。同一条交两次后端只执行一次。
- **提醒和计时**：AI 结果里有具体时间的提醒、倒计时、番茄钟，设备先记进本地提醒表（id `off-<条目>-<序号>`、计时
  `off-<条目>-t<阶段>`），到点照样响，按键确认照常排队；补交后后端记下它们对应的真实提醒，之后送到的确认能对上。
  说“做完了 / 删掉”的，设备上这条提醒就不响了。离线加的提醒按“稍后”，设备自己 10 分钟后再响。
  提醒列表（`/alarms`）现在带 `title`，后端不在时设备自己画提醒页（中文），有离线包就直接找 DeepSeek 合成“提醒：…”来朗读。
- **页面**：后端给的每一屏存一份（storage 分区，每屏 16 KB，最多 24 屏）。首页和 Claude 页一小时最多存一次，
  其他页内容变了最多十分钟存一次，过了零点就重存（省 flash 寿命）。连不上后端时翻页看缓存的，页脚换成
  “电脑离线 · 页面是 15:46 的 · 照常按住说话”，首页时钟照样本地走。电脑回来后下次同步换成最新的。
- **中文字库**（`main/cjk.cc`）：后端生成（GB2312 + ASCII，16 px 常规、20 px 粗体，约 1 MB），`/config` 的 `"font"` 是版本号，
  醒着时下载一次存进 storage 分区，版本记在 NVS（命名空间 `offline`，`font_v`）。没下载到字库时离线回复页只能写英文（照样朗读）。
- **怎么判断“电脑不在线”**：Wi-Fi 连着、请求根本连不上后端（`HttpResult::connect_failed`，或者 `/config` 没回应）就记下
  `offline_since`（RTC 内存，深睡保留）。知道不在线以后：说话直接走 DeepSeek，翻页直接看缓存，不再去等后端；醒着时每 30 秒
  用 1.5 秒超时试探一次后端，mDNS 最多 5 分钟重查一次；连上就恢复正常（补交、刷新提醒、换成最新页面）。
  录音上传时才发现连不上（请求没发出去）也会改走离线；请求发出去了但出错的，不重发（免得同一句执行两次）。
- 联网查询（交给 Sonnet）离线时不查：后端补交时，2 小时内说的就补查，结果下次同步送到设备。开 Claude Code 只能等电脑开着。
- 固件开了 HTTPS（`CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS`，根证书用 ESP-IDF 自带的证书包），mbedTLS 缓冲放 PSRAM
  （`CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC`）；TLS 握手在主任务里做，主任务栈从 10 KB 加到 16 KB。cJSON 的内存优先用 PSRAM
  （离线包、AI 回复几十 KB）。
- DeepSeek key 存在 flash 里没有加密：拿到设备的人能读出来。所以设置里可以给设备单独填一个限额的 key。

storage 分区布局（`main/store.h`）：0x000000 blobstore（时钟字模、状态条）、0x020000 离线包 A / B（各 128 KB）、
0x060000 离线 outbox A / B（各 64 KB）、0x080000 页面缓存（24 × 16 KB）、0x100000 中文字库（1.25 MB）。

## 结构

| 文件 | 内容 |
|---|---|
| `main/fridge_app.cc` | 主逻辑：唤醒原因、短唤醒（走时 / 同步）、交互循环、翻页、语音、提醒响铃、睡眠调度 |
| `main/timekeeper.cc` | 时区（POSIX 串）、校时、PCF8563 读写、时钟字模拼字 |
| `main/blobstore.cc` | storage 分区固定槽位：时钟字模包、状态条位图 |
| `main/display.cc` | 记住屏上画面，按变化矩形局刷，每 8 次局刷补一次全刷 |
| `main/voice.cc` | ES8311 录音（16 kHz，存 PSRAM，最长 30 秒）、后台放音、提示音 |
| `main/net.cc` | Wi-Fi（配网存的账号优先，再试编译进来的）、mDNS 找 `note4-fridge.local`、HTTP（设备令牌和电量、信号、`X-Ssid` 等状态头） |
| `main/provision.cc` | 配网：热点、设备上的网页和 JSON 接口、试连并保存账号 |
| `main/offline.cc` `main/cloud.cc` | 电脑不在线时：离线包、拼 AI 请求、离线时说的话（outbox）；HTTPS 直连 DeepSeek（识别、AI、合成） |
| `main/cjk.cc` `main/store.cc` | 设备自己画中文（字库）；storage 分区里离线包、outbox、页面缓存、字库的存放 |
| `main/ota.cc` | 无线更新：下载、校验、写另一个程序槽；新固件的确认和退回 |
| `main/keys.cc` | 10 ms 轮询三个按键，圆键给出按下 / 松开（按住说话），▼ / ▲ 按住 3 秒（关机 / 配网） |
| `components/zectrix_epd` | 官方 SSD2683 驱动，新增 `zectrix_epd_set_base_1bpp()`（深睡后不用全刷就能局刷） |
| `components/zectrix_board` | 官方板级组件：`InitMinimal()`（只走时的短唤醒用）/ `InitPeripherals()`（I2C、RTC、NFC） |

分区：nvs / otadata / phy / ota_0（4 MB，0x20000）/ ota_1（4 MB）/ storage（约 7.9 MB，布局见上面“电脑不在线时”）。

## 后端接口

见 `墨水屏\fridge\server\app\device_api.py` 开头的说明。
