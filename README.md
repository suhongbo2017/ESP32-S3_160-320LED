# P2.5 128×64 全彩面板（ESP32-S3 N16R8 / COM4）

> 串口：**设备固定在 COM4**（192.168.99.38 那块，`upload_port`/`monitor_port` 都是 COM4）。COM3 是另一块板（AP 模式），**禁止烧录**。USB 重插后编号若变，以 `pio device list` 里那个 CH340 且能访问 192.168.99.38 的为准。

## 0. 构建前必做

仓库**不包含**自签私钥（`certs/key.pem`、`certs/cert.h`）。首次编译前先生成，否则 `pio run` 会因缺 `cert.h` 失败：

```bash
bash tools/gen_cert.sh 192.168.99.38 192.168.99.8 p25.local
```

SAN 必须包含你实际访问用的 IP/域名；换地址后要重签并重烧。

## 1. 接线

面板 2×8 IDC 座子，逐行对应（owner 实测表）：

| 行 | 左 | 右 |
|----|----|----|
| 1 | R1 = GPIO4  | G1 = GPIO5 |
| 2 | B1 = GPIO6  | GND |
| 3 | R2 = GPIO7  | G2 = GPIO15 |
| 4 | B2 = GPIO16 | E = GPIO11 |
| 5 | A = GPIO18  | B = GPIO8 |
| 6 | C = GPIO17  | D = GPIO10 |
| 7 | CLK = GPIO14 | LAT = GPIO12 |
| 8 | OE = GPIO13 | GND |

- 面板 5 V 独立供电，必须与 ESP32 共地。
- 顶部 JOUT 是级联输出，单板使用时空置。
- 全部引脚避开 flash/PSRAM（26–37）、USB（19/20）、strapping（0/3/45/46）；启动时自检并打印 `[PIN] no conflict ...`。

## 2. 面板参数

- 型号丝印：**P2.5-12864-S23-V4.4**，320×160 mm，P2.5 间距。
- 像素：**128×64**；扫描：**1/32**（5 条地址线 A–E，E 必须接）。
- 驱动 IC 丝印不可读；默认 `SHIFTREG`（标准移位寄存器）路径正常，串口可切另外 5 种。

## 3. 定版参数与为什么

```
clock 10 MHz | clkphase 1 | colour depth 8 | latch_blanking 8
driver SHIFTREG | brightness 60 | min refresh 60 Hz | double buffer
几何 128x64 chain 1（E 驱动）
```

- **latch_blanking = 8**（库默认 auto 在 10 MHz 下给 4）。库把 OE 消隐脉冲放在每行首尾
  （`applyRowControlPulses()` 的 `row[0..latch_blanking]` 与 `row[width-1]`），4 个脉冲的窗口不够，
  最外两列会锁到上一 bitplane 的脏数据 → 黑底时左右两条边发蓝并闪。8 覆盖住了窗口。
  这是本次唯一的真正修复项，与电源、引脚、驱动 IC 都无关。
- **clkphase 必须 1**：相位 0 时整屏花。
- **colour depth 8**（6 也可用，颜色少一档）。
- **双缓冲**：每帧画完调用 `flipDMABuffer()`，否则重绘会撕裂（占用 2×64 KB 帧缓冲）。
- 亮度不影响正确性：`bright <0..255>`，当前默认 60；13（5%）只是放大边缘缺陷时用的测试亮度，**产品默认亮度待 owner 最终决定**，
  改亮度**不需要**重新校验 latch（latch 是时钟数，与 PWM 占空比无关）。

两条排查经验（已在本次案例中验证）：

- **整屏纯蓝不能证明帧尾没问题**：蓝边落在蓝底上本来就看不见，纯蓝满屏只能排除"蓝 LED 供电/走线不足"，对残留位没有分辨力。要用黑底 + 单点/单列才能看清。
- `CLKS_DURING_LATCH` 是**编译期常量**（`constexpr uint8_t CLKS_DURING_LATCH = 0`，库头文件注释写着 "Reserved for future timing adjustments"），没有任何 cfg 字段或命令能改；要试"每行多推一位"必须把库拷成本地 lib 打补丁。

库的硬约束（读 3.1.3 源码确认）：行地址就是 `row_idx` 直接写进 DMA 的 `BIT_A..BIT_E`（第 8–12 位），
`ROWS_PER_FRAME = height / 2`，所以本库**无法驱动高于 64 行的面板**；latch 上限被
`constexpr uint8_t MAX_LAT_BLANKING = 8` 写死。

## 默认画面

**开机默认：纯黑底 + 2px 纯蓝（0x001F）矩形边框**，无文字无数字无循环，四边四角闭合（x=0,1 / x=126,127 / y=0,1 / y=62,63 全蓝）。
串口 `border <1..4>` 参数化厚度，`b1`..`b4` 为快捷方式（N px = 嵌套 drawRect(i,i,W-2i,H-2i)，i=0..N-1，不越界）。带文字的 `label` 帧仍在命令里，但不再是开机默认。

## M1 内容通道（WiFi + HTTP）

- 串口 `wifi <ssid> <pass>`：写入 NVS（namespace `p25`）并重启进 STA；`wifi` 查状态；`wifi clear` 清凭据。
- 无凭据时自动起 SoftAP：SSID `P25-Panel`，密码 `12345678`，IP `192.168.4.1`（手机直连即可，无外网也能用）。STA 连接时 `WiFi.setSleep(false)`，避免与 LCD_CAM DMA 抢时序。
- 接口：
  - `GET /status` → JSON：mode / ip / ssid / rssi / bright / clock / depth / latch / width / height / heap / uptime_ms
  - `POST /clear`
  - `POST /bright?n=0..255`
  - `POST /image`，body 恰为 `width*height*2` 字节（128×64 → 16384），RGB565 **小端**，行优先左上起
- 示例：
  ```bash
  curl http://192.168.4.1/status
  curl -X POST "http://192.168.4.1/bright?n=120"
  python tools/gen_img.py img.rgb565 gradient   # 16384 B, 也可 solid/half/checker
  curl -X POST --data-binary @img.rgb565 -H "Content-Type: application/octet-stream" http://<ip>/image
  curl -X POST http://192.168.4.1/clear
  ```
- 板上自测：串口 `imgtest` 走与 `/image` 完全相同的解码/绘制路径（16384 字节、每字含 NUL；上半红 `0xF800`、下半蓝 `0x001F`），实测 `apply ... ok=1 in 32 ms`。
- **风险结论（WiFi 与 LCD_CAM DMA 共存）**：已实测。写凭据后板子在 STA 上（`[WIFI] STA connected ssid=… ip=192.168.99.38 rssi=-20`），PC 同网段用 curl：
  `POST /image` 连续 **40 次全部 200**（16 KB/次，含 multipart 与绘制），延迟 min 147 / median 264 / max 829 ms，
  期间 RSSI 稳定 −16…−18、无掉线、无重启、free heap 稳在 ~145 KB。结论：10 MHz / depth 8 / 双缓冲下
  WiFi 与 LCD_CAM DMA 可以共存，**不需要**降频；若将来加更高刷新或更大屏再复测。
- HTTP 层是自写的极简服务器（`WiFiServer` + 按 `Content-Length` 读原始字节），**不是** ESP32 WebServer：
  WebServer 只把表单体解析进 args，`arg("plain")` 在 16 KB 二进制时为 0。现在 `POST /image` 的
  `application/octet-stream`（`curl --data-binary`）和 `multipart/form-data`（`curl -F`）都收；
  非 16384 字节返回 400 并回报实际收到多少（16383 → got 16383、16385 → got 16386，都不崩）。
- 验收压测（本机 192.168.99.20 → 板子 192.168.99.38）：纯色/半红半蓝/棋盘/渐变四张各 25 次
  `POST /image` = **100/100 成功**，延迟 min 129 / median 202 / p95 396 / max 1965 ms，
  期间 rssi −19、heap 145380、无重启。

## M2 中文点阵

- 字库生成：`python tools/gen_font.py`（默认 `C:/Windows/Fonts/simsun.ttc`，16 px）。产出
  - `font.bin` **770,112 B** = 24,066 个 **GBK** 槽位 × 32 B（16 行 × 2 B，MSB 在左）；槽位号
    `idx = (lead-0x81)*191 + (trail-0x40)`（lead 0x81..0xFE = 126，trail 0x40..0xFE = 191；0x7F 非法，槽位保持全 0）；
  - `src/gbk_table.h`：**21,791** 条 `{unicode, gbk}`（按 unicode 排序，固件二分查找）。
- 烧字库到独立分区：分区表 `partitions.csv`（双 app 槽后）里是 **`font, data, spiffs, 0x510000, 0xC0000`**（768 KiB），
  `app0 0x10000 0x280000`、`app1 0x290000 0x280000`、`spiffs 0x5D0000 0xA00000`、`coredump 0xFD0000 0x10000`。
  固件按 label `"font"` 查找（`esp_partition_find_first(..., "font")`），改地址不用改代码；**旧地址 `0x610000` 已作废**。
  **烧写顺序（换分区表必须一次性 USB 重烧全部）**：
  ```bash
  pio run -t upload                                   # bootloader + 分区表 + app（app0）+ 其它镜像
  python -m esptool --chip esp32s3 --port COM4 --baud 921600 write_flash 0x510000 font.bin
  ```
  （顺序反了也能跑，但必须先让分区表与新 font.bin 匹配，否则字模索引错位会显示随机笔画。）
- 自检命令 `fontcheck <字符>`：串口打印该字的 unicode、GBK 码、槽位号，并把 16×16 点阵按 `#`/`.` 打成 16 行 ASCII art（不看屏也能核对字库）。
- **缺字处理**：GBK 里没有的字（emoji、扩展区汉字等）画一个空心方框占位，**不再照画无效字模**；
  串口打 `[FONT] missing U+XXXX`（每次最多 8 条），HTTP 响应里带 `"missing":N`。
- UTF-8 解码支持 1–4 字节；JSON 支持 `\uXXXX`（含代理对 `\uD83D\uDE00` → 一个码位）。
- **截断可见**：文本行数超出面板高度时，响应里 `"clipped":true,"lines":N`，串口打 `[TEXT] clipped N lines`；
  `/text` 的 `max_lines` 会改为纵向滑动，不会静默裁掉。
- 固件用 `esp_partition_read()` 按需读 32 B 字形（不做全量 mmap），UTF-8 → Unicode → GB2312 → 字模 → `drawPixel`。
- 半角 ASCII 走 Adafruit GFX 5×7 字模（6 px 步进），CJK 16×16（16 px 步进），行高 16 px。
- 接口 `POST /text`，JSON：
  `{"text":"...","color":"#RRGGBB","x":0,"y":0,"align":"left|center|right","scroll":true|false}`
  串口同能力：`text <utf-8…>`（白色、左对齐）、`scroll <utf-8…>`（青色跑马灯）。
- 实测：`text 中文点阵测试 123，ABC。` → `[TEXT] map U+4E2D=0xD6D0 U+6587=0xCEC4 U+70B9=0xB5E3 U+9635=0xD5F3 U+6D4B=0xB2E2 U+8BD5=0xCAD4  =20 1=31`；
  curl 发中文两段，第二段覆盖第一段；`scroll` 实测 1 px/帧、27 ms/帧（≈37 fps），总宽 142 px。
- **当前限制（未糊过去的部分）**：`size` 字段被忽略（只有 16 px 一档）；JSON 不支持 `\uXXXX` 转义；
  自动换行按"下一个字放不下就换行"，**不做避头尾/标点挤压**；极长文本用 `scroll` 横向滚动，不做纵向分页。

## M3 手机网页

`GET /` 返回内联 HTML（≈2.1 KB，无 CDN、无外部请求）：文本框、颜色选择、发送、清屏、亮度滑条。
JS 用 `fetch` 打 `/text`、`/clear`、`/bright`。校验：HTML 标签闭合无误、内联 JS 过 `node --check`；
真机验证需手机连同一网络后打开 `http://<ip>/`。

## 稳定性（连续上传）

- 启动打印复位原因：`[RST] reason=<n> <POWERON|PANIC|TASK_WDT|BROWNOUT|SW...>`（`esp_reset_reason()`）。
- 请求缓冲是**一次性分配的固定 18 KB**（`REQ_BUF_SIZE = 16384 + 2048`，优先 PSRAM），每个请求复用，不做 per-request `new`/`String`；
  超出容量直接回 `413 payload too large` 并丢弃，不 memcpy。
- 每个请求打印 `[HTTP] <method> <path> len=... -> <code> in <ms> heap=<free> maxalloc=<largest> uptime=<ms> stackmin=<words>`。
- 启动打印复位原因，并用 RTC_NOINIT 留痕上一次运行：`[RST] reason=<n> <名字>` + `[RST] last run before this boot: uptime=… heap=… maxalloc=… requests=…`。
  若哪天异常重启，这两行就能区分 panic / WDT / brownout / 软复位，而不用猜。串口 `reboot` 可用于验证这条留痕链。
- HTTP 热路径**不用 String**：请求行/头部用定长 `char[]` + `strtok` 风格解析，响应写入静态 4 KB `respBuf`，
  JSON 字段用小函数直接拷进定长缓冲。这样每请求零动态分配。
- 复现过的崩溃与修法：早期版本用 ESP32 `WebServer`，16 KB 二进制体经 `arg("plain")`/multipart 解析时每次分配大 String，
  连续上传到第 ~24 张会重启；换成按 `Content-Length` 直读固定缓冲后消失。
- 验收数据（本机 → 板子，multipart，每张 16384 B）：
  - 200 张、间隔 100 ms：**200/200 成功**，59 s；
  - 200 张、不间隔：**200/200 成功**，39 s；
  - 期间 `uptime_ms` 单调增长（无复位）、`/status` 的 heap 在 146–148 KB 波动不单调下降、rssi −18、无 panic。
- 已知限制：一个连接一次请求（不做 keep-alive）；body 上限 18 KB（超出回 413）；`/bright` 只接受 `?n=0..255`；
  未测多客户端并发、未测 AP 模式下的上传压测、未测弱信号（详见 docs/ACCEPTANCE.md 第 4 节"没有测到的项"）。
- 每请求新建一条 TCP 连接（`Connection: close`），因此每张图都会产生 PCB/TIME_WAIT 状态；实测 free heap 300 张内
  从 143468 缓降到 141144（约 −8 B/张，且样本间有回升），`maxalloc` 在 131060/135156 之间跳变。未观察到由此引发的崩溃，
  但这一项**没有彻底证明无泄漏**，需要更长的跑机（上万张）才能定论。

## 内容功能（A/B/C）

### A 滚动字幕

`POST /text` 的滚动参数：`scroll:true`、`speed`（ms/px，20–300，默认 40）、`loop`（true=无限循环 / false=走完一遍停住）。
串口：`scroll [speed] <text>`（如 `scroll 40 你好世界`）。实测速度校准（串口 `[TEXT] scroll ... step=..ms`）：
请求 20 ms/px → 实测 20.0；请求 60 → 60.2；请求 200 → 200.0。绘制单帧约 17–19 ms，所以低于 ~20 ms 时会跳像素推进速度。

### B 多行排版

参数：`align`（left/center/right）、`line`（行距 10–32 px，默认 16）、`max_lines`（1–8，默认 4）。
文本按面板宽度自动折行（不拆字、不越界）；折出的行数 > `max_lines` 时自动改为**纵向滑动**（每次 1 px，`speed` 控制），
`loop:false` 时滑到底停住并打印 `[TEXT] vscroll finished`。行数不超时走静态渲染。
实测：16 行文本 + max_lines=4 → `[TEXT] vscroll 16 lines (max_lines=4) lineH=16 speed=60ms loop=1`；
25 行 + max_lines=3 + lineH=18 → `vscroll 25 lines (max_lines=3) lineH=18 speed=30ms loop=1`；
两行文本 + max_lines=4 → `[TEXT] layout 2 lines fit in max_lines=4, static`。

### C 网页预设

`GET /` 现 4832 B，除文本框/颜色/对齐/滚动（速度·循环）/行距/最多行/亮度外，还有三个按钮：
「中文测试」「时钟占位」「清屏」，全部复用既有接口（`/text`、`/clear`），**没有新增固件接口**。
发送按钮有 1 s 节流并在失败时显示 `失败 HTTP <code> <响应体>`。

## 解码可行性（独立 bench，未合并进主固件）

工程在 `bench/`（独立 PlatformIO 项目，`pio run -d bench` 编译，`pio run -d bench -t upload` 烧到同一块板）。
三张测试图：`test_320x240.jpg`（20,122 B）、`test_256x256.png`（1,111 B）、`test_160.gif`（5,245 B，8 帧）。

实测（ESP32-S3 N16R8，PSRAM 8 MB，Arduino 2.0.17 内核）：

| 栈 | 结果 | 时间 | 内存 |
|----|------|------|------|
| JPEGDEC (bitbank2) 320×240 → RGB565 | **成功** | **29.5 ms** | 目标缓冲 153,600 B（放 PSRAM） |
| lodepng 256×256 → RGBA | **成功** | **68.8 ms** | 输出 262,144 B（放 PSRAM）；解码本身几乎不额外占堆 |
| tjpgd (Bodmer TJpg_Decoder 1.1.0) 数组模式 | **失败** | 6 µs 返回 | `getJpgSize`/`drawJpg` 都返回 `JDR_INP(2)`（输入流错误），换 PSRAM 副本、换 flash 原地读都一样 |
| AnimatedGIF 2.2.3 160×160 | **半成功** | — | `open()` 返回 `GIF_SUCCESS(1)`、canvas 160×160；但 `playFrame()` 在 32 KB 独立任务里不返回，未得到帧率 |

两个坑值得记下来：

1. **解码器对象不能放在 loop 任务栈上**。`TJpg_Decoder` 内含 3 KB+ 工作区、`JPEGDEC` 上下文更大，8 KB 的 `loopTask`
   栈会直接溢出（表现为任务抖动 / 复位）。改成文件作用域静态对象后 JPEGDEC 立刻正常。要做设备端解码，必须
   用独立任务并给 ≥16–32 KB 栈，或者把对象静态化。
2. **GIF 仍未跑通**：`AnimatedGIF` 能打开并识别 160×160，但同步 `playFrame()` 挂住不返回。要支持动图，得进一步
   排查（换异步 `playFrame(false)` + 自管帧缓冲，或换库），当前不能承诺帧率。

据此对 128×64 输出的成本估算（解码 + 上屏）：
- JPG：解码 29.5 ms + 面板推送约 32 ms ⇒ **约 16 帧/秒**上限（且只算单帧静态图）；
- PNG：解码 68.8 ms + 32 ms ⇒ **约 10 帧/秒**；
- 若做成 A（全设备端，含缩放/适配），还要再加一次缩放（128×64 目标），成本另计。

**结论**：JPG 设备端解码可行且够快（JPEGDEC）；PNG 可用但慢一档；GIF 动画目前没有可用的验证结果。

## 字号 1× / 2× / 3×（16 / 32 / 48 px）

`/text` 与 `/notify` 都接受 `size`：`1`（默认，16 px）/ `2`（32 px）/ `3`（48 px）；`size>3` 或 `<1` → `400 size must be 1..3`。

- 放大方式：16×16 字模**逐像素最近邻放大**（每个点亮像素画成 `size×size` 的实心块，`fillRect`），不做任何平滑，
  所以 3× 时笔画仍是硬边。ASCII 用 GFX 字体 `setTextSize(size)`（同样是整数放大）。
- 排版随之变化：每行可容纳 `128/(16*size)` 个汉字（1×→8、2×→4、3×→2），行高 `16*size`；
  自动换行仍按"不拆 ASCII 单词、CJK 标点不落行首"，只是字宽按 `16*size`、ASCII `6*size` 计算。
- 垂直：`size`×行数超过 64 时沿用 `max_lines` 纵向滑动；不滑动时超出的行**不画到屏外**（`clipped:true` 如实回报）。
- 响应带 `size`/`cols`/`lines`/`clipped`/`missing`/`hash`；串口打 `[TEXT] size=2 cols=4 lines=2 …`。
  **`hash` 是"已绘制字形流"的 FNV-1a**（字符码 + 坐标 + 颜色），不是帧缓冲导出——它足以判定"同一文本不同字号必然不同、
  同参数必然相同"，但不代表像素级 CRC。
- 网页文字页新增「字号」三档与 128×64 预览画布：预览按设备的换行规则（`16*size` / `6*size` 单元格）绘制，
  文案里同时给出"共 N 行 / 屏上可显示 M 行 / 每行最多 K 个汉字"。实测页面 `wrapLines()` 与设备一致：
  同一 8 字文本 → 1× 一行、2× 两行（每行 4 字）、3× 六字文本三行（每行 2 字）。

## 网页结构（两页）

`GET /pageinfo` 返回 `{"build":...,"bytes":...,"fnv":"0x…","has_stage":true,"has_box":false}` —— 用于判定客户端拿到的是不是当前页面
（`fnv` 是所服务的 image 视图页面的 FNV-1a；`has_box` 恒为 false，因为旧的拖框已删）。
页面标题右侧带 **build 标记**（`p25-<编译日期>-<时间>`），用于判定浏览器是否还在跑旧页面（`GET / | grep 'build p25-'`）。
同一个内嵌文档按路由注入视图，`/`、`/text.html`、`/image.html` 都返回**同一份外壳**（只有首屏标记不同）；
`/music.html` 已移除，返回 **302 → /**。
导航用 `history.pushState` 切 section、不整页刷新；页面加载后会对两个视图路由各发一次 `HEAD` 自检，异常时在顶部提示。
全部响应 `Cache-Control: no-store` 并支持 `HEAD`：

| 路由 | 视图 | 内容 |
|------|------|------|
| `GET /` 或 `GET /text.html` | 文字 | 通知（队列 8）、滚动字幕、静态多行文本、idle 画面、亮度 |
| `GET /image.html` | 图片 + 动图 | 图片：选图 → **固定 2:1 视窗里拖动/捏合图片** → 128×64 实时预览 → 发送；动图：选 GIF → **同款 2:1 视窗 `#gstage` 定构图** → 上传全部帧播放（见下节） |
| `GET /music.html` | — | **已移除**：302 → `/`（2026-11-30，音乐律动功能取消，只有文字与图片两页） |

图片页交互（手机相册"设头像"式，**不再拖框**）：

- 上方是**固定 2:1 的视窗**，元素 id 是 **`#stage`**（与验收脚本一致）：
  `#stage{box-sizing:border-box; box-shadow:inset 0 0 0 2px #2d7ef7; width:min(100%,76vh); aspect-ratio:2/1; max-height:38vh; overflow:hidden; touch-action:none}` ——
  `width` 用 `min(100%,90vh)` 保证被 `max-height:45vh` 截断时仍精确 2:1（390×844 / 360×640 / 1280×800 / 768×1024 四种视口复算过）。
  **选图前 `#stage` 带 `hidden` 且 `display:none`**（没有视窗、没有手柄），选图后才 `hidden=false` + `.on` 显示；
  旧版的拖框 `#box` 与手柄已从页面删除（`grep id="box"` = 0）。
  图片 `position:absolute; left:0; top:0; will-change:transform`，用 `transform: translate() scale()` 移动缩放，**不参与文档流**，不会把页面撑高。
- 单指/鼠标拖动 = 平移；双指捏合 = 缩放；滚轮 = 以指针为中心缩放；缩放滑条 100–300%；双击视窗 = 重置到"适应"。
- cover 语义：`coverScale = max(视窗宽/图宽, 视窗高/图高)`，`zoom ∈ [1,3]`，每帧 clamp 保证图片**完全覆盖视窗**（不会露黑边）。
- 视窗内叠 8×4 网格（`background-size: 12.5% 25%`）＋细边框，提示"这就是屏上范围"。
- 按钮：`适应 (cover)` / `原图 1:1`（1 源像素 = 1 CSS 像素，若被 `MAXZOOM` 限制会如实取上限）/ `重置`。
- **`computeCrop()` 是唯一把视窗反推成源图坐标的函数**，实时预览与发送共用它，避免两套逻辑漂移；
  预览画布 128×64 直接 `drawImage(img, crop…)`，并显示 `x/y/w/h px` 与缩放百分比。
- `#vp` 带 `touch-action:none` + `overscroll-behavior:contain`，只监听 pointer 事件（`pointerup/pointercancel/lostpointercapture` 都复位手势状态）。
- 布局自检：页面加载与每次选图/`resize` 后跑 `layoutCheck()`——视窗高度超过 `45vh+3px`、宽高比偏离 2 超过 0.15、
  或 `documentElement.scrollHeight > innerHeight*1.6` 时，控制台 `console.warn('[layout] …')` 并在顶部红字提示。
- 数学自检（Node 跑同一套表达式，视窗 640×320）：512² / 4000×3000 / 128×64 / 100×1000 / 3000×1000 五种图，
  fit 与 3× 缩放下 `crop` 始终 **2:1 精确**、落在源图内、且图片始终覆盖视窗（bad=0）。

旧版细节（已废弃，仅留档）：
- 选框：拖动框体移动、拖左上/右下圆点缩放，**始终保持 2:1**（宽度取偶数，`h=w/2` 精确），边界自动夹紧到源图内；
  **初始选框是"最大 2:1 矩形的 75%"并居中**，四向都留出可拖余量（满幅会让横向拖动被 clamp 吃掉，看起来像"拖不动"）；
- 三个辅助按钮：`全图 (最大 2:1)` / `居中复位` / `按图适配`；拖到边界时边框闪橙色提示"到边了"；
- `#wrap` 与 `#box` 都带 `touch-action:none`（Android Chrome 才不会把拖动当滚动），`#wrap` 另有 `overscroll-behavior:contain`；
  处理 `pointercancel` / `lostpointercapture`，系统手势打断后下一次触摸不会跳变；
- 实时显示选框在源图中的 `x/y/w/h`（像素），便于精确对位；
- 右侧 128×64 画布把选框内容按**实际发送参数**缩到 128×64 画出（亮度/反色在预览里生效；量化/抖动由设备端做）；
- 发送只发选框区域，输出仍是 128×64 RGB565 16384 B：处理选 `1:1 原样` → `/image`，选风格 → `/pixel?size=128x64&style=…`；
- 选框内全黑（解码失败）时拒绝发送并提示。
页面大小：每个路由约 **15.8 KB**（单文档 + 视图注入），内联 JS `node --check` 通过。

## 动图（GIF）网页：`#gstage` 定构图

动图区块在 `/image.html` 里，与图片页共用同一套交互语义：

- 选 GIF 后出现 **`#gstage`**（与 `#stage` 同一段 CSS：`min(100%,60vh)`、`aspect-ratio:2/1`、`max-height:none`、inset 边框、`overflow:hidden`、`touch-action:none`），画首帧，拖动/捏合/滚轮/双击复位，按钮 `适应 (cover)` / `原图 1:1` / `重置` + 100–300% 滑条；
- **`computeGifCrop()` 是唯一把 GIF 视窗反推成源图坐标的函数**（偶数宽、`h=w/2`，与 `computeCrop()` 同构），上传时**所有帧共用这一个矩形**，否则逐帧边界不同会抖；
- 解码与内存：只解前 `min(总帧数, 设备上限)` 帧（上限由 `/anim/status` 的 `max_frames` 决定，当前 100），320 帧 GIF 在 100 上限下只解 100 帧，省约 3.3 MB 与一半以上解码时间；
- 上传路径不变：`POST /anim/begin` → 逐帧 `POST /anim/frame` → `POST /anim/play`；`GET /anim/status` 回 `frames/cur/playing/fps_max/max_frames`；
- 构图一致性验收方法（可复现）：用四象限图案的 GIF，裁纯色区上传后 `GET /frame`（128×64 RGB565）应单色；裁跨象限区域后设备四角颜色应与裁剪边界一一对应。

页面体积与缓冲：`GET /image.html` 现在是 **48,549 B**，固件 `RESPBUF_SIZE = 65536`（PSRAM 优先）。**改页面后必须核对**：`curl -s -o NUL -w "%{size_download}" http://192.168.99.38/image.html` 的长度与源码去 CR 后一致，且 `curl -s .../image.html | tail -c 20` 是 `</script></body></html>`——超缓冲会静默截断，页面看着能开但 JS 是半截。

空闲唤醒：STA 一律 `esp_wifi_set_ps(WIFI_PS_NONE)`，并在 `ARDUINO_EVENT_WIFI_STA_CONNECTED` / `STA_GOT_IP` 回调里**重设一次**（重连/漫游会把驱动省电改回 DTIM）；另有 20 s 一次的 UDP 保温包刷新 ARP。实测空闲 60 s 后首个 `GET /status`：**31–64 ms**（修复前 1.9 s 不 ping、2–6 s 长空闲）；`/status` 的 `sleep` 应为 0。

## POST /pixel（方案 B：设备只做像素化）

上游给中等尺寸 RGB565，设备缩到 128×64 再做像素化/量化/抖动后上屏。**不做设备端 JPG/PNG/GIF 解码。**

- body：`128x64`（16,384 B，**UI 与日常只用这个**）或 `256x128`（65,536 B，**实验性、未在真机手机验证**）；
  尺寸由 query 的 `size=` 决定（缺省 `128x64`）。256×128 的已知现象：多数内容正常，边缘/超出部分会出现零星像素点，
  原因未定位（raw 模式哈希与 PC 复算完全一致，说明缩放与打包没问题，问题更可能在浏览器把大图交给 canvas 的那一步）。
  长度不符 → `400` 并回报应有/实收；**body > 65,536 B → `413 payload too large`**。
- 内存：请求缓冲 **67,584 B**、像素化中间缓冲 **24 KB(rgb) + 16 KB(frame)** 全部**一次性分配到 PSRAM**（启动日志
  `[HTTP] request buffer 67584 bytes at 0x3d… psram=1`），不占内部 RAM；内部堆实测 heap 130,844 / maxalloc 120,820，
  跑完 4 次 /pixel 后 130,832 / 120,820（无单调下降）。
- query：`style=photo|pixel|mono|duo`、`blocks=1|2|4`、`levels=2..64`、`dither=0|1`、`bright=-100..100`、
  `contrast=-100..100`、`invert=0|1`、`fg/bg=#RRGGBB`（mono/duo 用）。
- 处理链（固定顺序）：缩放（256×128 时 2×2 box 平均）→ 块平均（blocks）→ 亮度/对比 → 量化（Bayer 4×4 有序抖动，dither=1）→ 反色 → 上屏。
- **`photo` 也会量化**：levels=32 的每通道量化，对 128×64 输入同样生效，所以它 **不等于** `/image` 的位级原样。
  需要位级原样请用 `style=raw`（实测：同一 16384 B 帧，`raw` 的哈希 = 该帧 FNV-1a `0x0F65CDC5` 完全一致；
  而 `photo` 是 `0xE14B99C5`）。`duo` 用默认黑白两色时与 `mono` 哈希相同（两者都只输出黑白），
  传 `fg`/`bg` 才不同（实测同一帧：mono `0x131BD8CF`、duo 自定义 `#FF3300`/`#001166` → `0x5DC1B346`）。
- 预设：`photo` = blocks1/levels32/dither0；`pixel` = blocks2/levels6/dither1；
  `mono` = 亮度阈值二值（黑/白）；`duo` = 二值 + `fg`/`bg` 两色（默认 `#FFFFFF`/`#000000`，响应里回显实际值）；
  `raw` = **只做缩放、不做任何风格化**，用于核对缩放链：2×2 块内每通道按 `(v<<(8-b))|(v>>(2b-8))` 展开到 8 位、
  求和后 `(sum+2)/4`、再 `>>3/>>2/>>3` 折回 RGB565；128×64 输入原样通过。PC 上按同样公式可算出与设备一致的哈希
  （实测随机噪声 256×128：本地期望 `0x2944036D` = 设备返回 `0x2944036D`）。
- 响应：`{"ok":true,"src":"256x128","out":"128x64","style":"pixel","blocks":2,"levels":6,"dither":true,"fg":"#FFFFFF","bg":"#000000","hash":"0x05514C75"}`
  （`fg`/`bg` 是实际生效值；`fg`/`bg` 支持 `#RRGGBB`、`%23RRGGBB`、裸 `RRGGBB`）
  `hash` 是**最终 128×64 RGB565 帧的 FNV-1a 32 位哈希**，串口同时打 `[PIXEL] style=… blocks=… levels=… hash=0x…`；
  串口命令 `pixelhash` 打印上一次上屏的哈希，便于不看屏对齐。
- `/image`（1:1，16,384 B）保持原样可用。
- 只支持 `Content-Length`：带 `Transfer-Encoding: chunked` 的请求直接回 `400 chunked transfer-encoding not supported`，
  串口打 `[HTTP] chunked rejected`（不会当 0 长度处理）。
- 所有响应带 `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` + `Pragma: no-cache` + `Expires: 0`，**不发 ETag**
  ——避免手机浏览器继续用旧版页面。支持 `HEAD`（只回头部）。

实测哈希（同一输入同参数可复现；`grad`=水平/垂直渐变，`checker`=8px 棋盘）：

| size | image | photo | pixel | mono | duo |
|------|-------|-------|-------|------|-----|
| 256x128 | grad | 0xE14B99C5 | 0x05514C75 | 0x131BD8CF | 0x157CE117 |
| 256x128 | checker | 0xDA44BDC5 | 0xA6910BC5 | 0xDA44BDC5 | 0xB8A4BDC5 |
| 128x64 | grad | 0xE14B99C5 | 0x05514C75 | 0x131BD8CF | 0x157CE117 |
| 128x64 | checker | 0x20A0BDC5 | 0xFBFB63C5 | 0x20A0BDC5 | 0xAF20BDC5 |

（纯黑白输入下 `photo` 与 `mono` 必然同哈希——两者都只输出黑/白两色，不是 bug。）

## 图片（第一批：浏览器/脚本转码，固件不解码）

帧格式固定：**128×64，行优先，从左到右、从上到下，每像素 2 字节 RGB565 小端**（`RRRRRGGG GGGBBBBB`，
低字节在前），整帧 **16384 B**。`POST /image` 收 multipart 或裸 body，长度必须恰为 16384。

网页（`GET /` 的「图片」区块，纯 canvas 2D + 原生 JS，无 CDN）：
1. 选图（`<input type="file" accept="image/*">`）→ 浏览器内缩放到 128×64；
2. 适配三选一：`contain`（等比缩放、留黑边，默认）/ `cover`（等比铺满、裁切）/ `stretch`（拉伸变形）；
3. 可勾选 **抖动**（Floyd–Steinberg 误差扩散在 canvas 里做）、**反色**，并可调 **亮度 −100..+100**；
4. 128×64 缩略预览；点「发送图片」以 multipart 上传，回执显示 `已上屏 ok 16384（16384 B）` 或失败原因。
   图片请求**不走 1 s 发送节流**（一次性动作），但同一时间只允许一个上传在飞。

命令行：
```bash
python tools/img2rgb565.py --in photo.jpg --out frame.rgb565 --fit contain --dither --brightness 10
python tools/img2rgb565.py --in photo.png --post --fit cover --host 192.168.99.38
# gif 取第一帧；--invert；--bg '#101010'；输出恒定 16384 B
```
自校验：把生成的帧解回 RGBA 与缩放后的源图逐像素比，最大通道误差 4/255（5-6-5 量化本身约 ±8），说明打包顺序正确。

**当前不做**：设备端 PNG/JPEG 解码、GIF 多帧动画（动画帧率受"单客户端约 30 张/秒"约束，需实测后再定）。

## 内容层速查（可直接照抄）

`ip` 换成板子地址（STA 例 `192.168.99.38`，AP 模式为 `192.168.4.1`）。

```bash
# 1 通知（队列 8，满则丢最旧）
curl -X POST -H "Content-Type: application/json" \
  --data '{"text":"开会 10:30 会议室 A","color":"#ffffff","align":"center","hold_ms":3000,"bg":"#000000"}' \
  http://192.168.99.38/notify
# -> {"queued":true,"len":1,"dropped":0}

# 2 滚动字幕（speed_ms = 每像素毫秒数，20..300；speed_px 1..8 为旧单位，映射 400/p ms/px）
curl -X POST -H "Content-Type: application/json" \
  --data '{"text":"滚动字幕 ABC 123","color":"#00ffff","speed_ms":80,"loop":true}' \
  http://192.168.99.38/marquee
# -> {"marquee":true,"speed_ms":80,"speed_px":0,"loop":true}

# 3 立即停止（回 idle，清空队列）
curl -X POST http://192.168.99.38/stop
# -> {"ok":true,"mode":"idle"}

# 4 /idle 已 deprecated：待机画面固定为本机 IP 横向滚动，text 被忽略
curl -X POST -H "Content-Type: application/json" \
  --data '{"text":"anything"}' http://192.168.99.38/idle
# -> {"ok":true,"deprecated":true}

# 5 静态/多行文本（可选 scroll、line、max_lines）
curl -X POST -H "Content-Type: application/json" \
  --data '{"text":"第一行\n第二行 中文","color":"#00ff88","align":"center","line":18,"max_lines":4}' \
  http://192.168.99.38/text
# -> ok

# 当前帧（128x64 RGB565 小端，正好 16384 B，Content-Type: application/octet-stream）
# 像素级验收：文字行以外必须是黑的、边缘不应出现孤立点
curl -s http://192.168.99.38/frame -o frame.raw && ls -l frame.raw

# 状态（含 net/ip/ip_mode/mode/queue/dropped/heap/maxalloc/uptime/loop_busy_ms/max_block_ms/
#       marq_x/marq_speed_ms/marq_total）
curl http://192.168.99.38/status
# -> {"net":"STA","ip":"...","mode":"idle","queue":0,"dropped":0,
#     "loop_busy_ms":2,"max_block_ms":18,...}
# loop_busy_ms：最近 1 秒里 loop() 自己占用的毫秒数；max_block_ms：最近 1 秒里单次 loop 最长耗时。
# 请求慢时先看这两个数——它们高说明是渲染/阻塞调用，低说明是网络或 accept 排队。
```

命令行封装（stdlib，默认 1 次/秒、重试 3 次后停止）：
`tools/push_notify.py --text … --colour … --hold-ms …`、`tools/push_marquee.py --text … --speed-px … [--no-loop|--stop]`、
`tools/push_text.py --text …`、`tools/push_image.py --pattern gradient`、
`tools/push_gif.py --in a.gif [--fit contain|cover|stretch] [--fps 16] [--max-frames N] [--once]`（动图：`/anim/begin` → 逐帧 → `/anim/play`，`--stop` 只停播放；
`--max-frames` 默认取 `/anim/status` 的 `max_frames`，结束时按 `shown`/`elapsed_ms` 打印实测播放 fps）。

常见错误：缺 `text` → `400 missing "text"`；body > 18 KB → `413 payload too large`；未知路径 → `404 not found`。
通知/滚动/idle 改的是"内容层"，显示参数（10 MHz / phase1 / depth8 / latch8 / 双缓冲）与引脚不受影响。

## 通知 / 滚动字幕 / idle（第一批）

全部在 `loop()` 里推进状态机，**不阻塞**：通知停留期间、滚动期间 `/status` 照常响应。

| 接口 | 请求 | 成功返回 |
|------|------|----------|
| `POST /notify` | `{"text":"…","color":"#RRGGBB","align":"left|center","hold_ms":3000,"bg":"#000000"}` | `{"queued":true,"len":N,"dropped":M}` |
| `POST /marquee` | `{"text":"…","color":"#RRGGBB","speed_ms":80,"loop":true}`（`speed_px` 1–8 仍兼容） | `{"marquee":true,"speed_ms":N,"speed_px":P,"loop":true|false}` |
| `POST /stop` | 无 body | `{"ok":true,"mode":"idle"}` |
| `POST /reboot` | 无 body | `{"ok":true,"reboot_in_ms":800}`（800 ms 后重启） |
| `POST /idle` | **deprecated**：待机改为滚动本机 IP，`text` 被忽略（保留路由以免旧脚本报错） | `{"ok":true,"deprecated":true}` |

行为与边界：

- 通知队列容量 **8**，满了丢弃最旧并自动播放新的；`dropped` 是**累计**丢弃数（不清零）。
- `hold_ms` 钳制在 200–60000；一条播完自动播下一条，队列空则回 idle。
- 中英混排时 ASCII（5×7 字模，8×sc 字格）与汉字**贴底对齐**：字格起点 = `y + 9*sc`，普通字符的墨迹底行
  正好落在汉字格底边 `y + 16*sc - 1`（sc=1/2/3 实测墨迹行 33..39 / 34..47 / 35..55）。
  字模第 8 行是下伸部（g/j/p/q/y），在字格底被裁掉，保证 ASCII 不会画进下一行。
- 滚动字幕自右向左，**按字符推进**（从完整字符边界开始绘制），越界像素**逐像素严格裁掉**，不会折行到下一行的左下角；
  英文/数字用与汉字相同的裁剪路径（内置 5×8 字模，不再走 Adafruit `write()` 的自动换行）。**`speed_ms` = 每像素毫秒数（20–300，默认 40）**，按时间表推进（每 `speed_ms` 走 1 px）；
  `speed_px` 1–8 是旧单位，映射为 `400/p` ms/px：1→300、2→200、3→133、4→100、5→80、6→67、7→57、8→50，
  响应里回显实际生效的 `speed_ms` 与来源 `speed_px`（用 speed_ms 时为 0）。`loop:false` 播完回 idle；`/stop` 立即回 idle 并清空队列。
- **待机（M_IDLE）现在是本机 IP 横向滚动**：文本 `IP <本机地址>`（STA 用 `WiFi.localIP()`，AP 兜底用 `WiFi.softAPIP()` → `IP 192.168.4.1`，都没有则 `IP --`），
  黑底 + `idleColour`（默认白），16 px 字高、`idleSpeedMs = 40 ms/px`（与滚动字幕默认档相同），从右向左滚动并连续循环；
  每次进入待机 / IP 变化时重新取文本并从头滚。`/status` 增加 `idle` 字段给出当前待机字符串（如 `IP 192.168.99.38`）。
  IP 滚动只在空闲时占用面板：通知 / 图片 / 动图 / pixel / 静态文本 / 字幕出现时让位（`idleScroll=false`），结束后回待机继续滚；
  `/clear` 的 `blankHold` 仍是最高优先级（黑屏时不滚，直到有内容请求清除它）。
  `idleText` 不再显示，`/idle` 路由保留但忽略 `text`，返回 `{"ok":true,"deprecated":true}`。
- 换行规则（通知与多行文本共用）：每行不超过面板宽度；**ASCII 单词不拆开**；**CJK 标点不落行首**；不拆 UTF-8 序列；超出面板高度的行直接裁剪（不报错）。
  未做的避头尾细则：不做数字/单位/引号配对等更细规则，也不做行末标点挤压。
- 错误统一 400 + 原因（如 `missing "text"`）；body 上限仍是 18 KB。

## 稳定性与已知约束（连续上传）

- **已验证**：修复后 400 张（无间隔）+ 200 张（100 ms 间隔，第三方复测）全部成功，`uptime_ms` 单调增长，**无复位**；
  另加我方 300 张一轮同样 100%。累计 1000+ 张连发未复现重启。
- **根因**：旧实现用 ESP32 `WebServer` 解析 16 KB 二进制体时**每请求分配大 `String`**，连续数十张后堆碎片化 → 概率性崩溃重启
  （短序列通过不代表稳定）。
- **修复**：按 `Content-Length` 直读**固定 18 KB 缓冲**（优先 PSRAM，每请求复用）+ **热路径零 `String`**；超出缓冲回 `413`。
- **现存约束**：一条连接一次请求（无 keep-alive）；body ≤ 18 KB；单张绘制约 32 ms；单客户端约 **30 张/秒**。
- **未测**：多客户端并发、弱信号（rssi < −70 dBm）、AP 模式压测、上万张长跑下的 heap 缓降
  （实测约 8 B/张，疑与每连接 PCB/TIME_WAIT 有关，keep-alive/连接复用当前不做）。
- 排查工具：启动打印
  `[RST] reason=<n> <名字>`、`[RST] rtc_get_reset_reason()=<n>`、brownout 阈值（本内核未以 sdkconfig 宏暴露时如实说明），
  以及 `[RST] previous run: uptime=… heap=… maxalloc=… requests=… mode=… last=<最后一条 HTTP 路径>`；
  安全推送用 `tools/push_text.py` / `tools/push_image.py`（默认 1 张/秒、重试 3 次后停止）。

## 功耗压测

`tools/powstress.py`：串口 `pwr 100`（关 AGC）→ `boost` → `bright 255` → N 张纯白整帧 `POST /image`，
报成功/失败帧数、uptime 是否单调、`frame_mean/eff_bright/est_mA/heap/maxalloc/boost_left_s`，并抓 `[PWR]`/`[RST]` 串口行，结束时自动复原 `pwr 60` + `boost off`。

```
python tools/powstress.py --frames 100 --budget 100 --port COM4   # 真实余量（AGC 关）
python tools/powstress.py --frames 100 --budget 60                # 默认限流下的表现
```

## 合并烧录镜像

`p25-full-<build>.bin`（bootloader + 分区表 + app，16 MB 配置，偏移 0x0）用于不经过 PlatformIO 直接烧另一块板：

```
python %USERPROFILE%\.platformio\packages\tool-esptoolpy\esptool.py --chip esp32s3 \
  -p COMx -b 460800 write_flash 0x0 p25-full-<build>.bin
```

烧完用 `GET /pageinfo` 核对：返回里带 `mac` 与 `uptime_ms` 才是带指纹的这一版（这两个字段 2026-11-29 21:20 起才有）。

## HTTPS 与安全上下文（自签证书，:443）

浏览器只把 `https://` 和 `localhost` 当安全上下文；`http://192.168.99.38/` 里 `navigator.mediaDevices` 不存在，
麦克风必然被拒。因此固件同时开 **HTTP:80**（脚本/回归/老页面）和 **HTTPS:443**（手机直接用麦克风），两者共用同一个
请求解析器和全部路由。

### 生成证书（IP 变了必须重签）

```bash
tools/gen_cert.sh                                  # 默认 SAN = 192.168.99.38 + p25.local，10 年
tools/gen_cert.sh 192.168.99.38 192.168.99.8 p25.local   # 多个地址/域名：点分四段按 IP:，其余按 DNS:
pio run -t upload                                  # certs/cert.h 变了，必须重新编译烧写
```

- 参数不设上限（约 250 字符以内），`gen_cert.sh` 自动判断 IP 与 DNS：`192.168.99.38 192.168.99.8 p25.local`
  会生成 `IP:192.168.99.38, IP:192.168.99.8, DNS:p25.local`——**同时覆盖 DHCP 给的地址和静态地址**，
  换网段/地址飘了也不至于立刻失配。
- 当前仓库里的证书已按 `192.168.99.38 + 192.168.99.8 + p25.local` 生成；再签别的地址记得保持这三项或在
  `cert.h` 里追加。

- 产物：`certs/cert.pem`、`certs/key.pem`（给 openssl 检查用）＋ `certs/cert.h`（固件真正编译进去的那份）。
- 用 **EC prime256v1** 而不是 RSA-2048：握手在 S3 上便宜几倍，cert 620 B / key 242 B，直接进 flash 的 rodata
  （不加分区、不进 NVS；代价是换证书要重编译，这与"私钥不该在运行时被改写"一致）。
- 查看：`openssl x509 -in certs/cert.pem -noout -subject -ext subjectAltName` →
  `IP Address:192.168.99.38, IP Address:192.168.99.8, DNS:p25.local`。
- **SAN 不含手机访问的 IP 时，Chrome 会报 `ERR_CERT_COMMON_NAME_INVALID`，手机上几乎无路可走**；
  自签告警（`ERR_CERT_AUTHORITY_INVALID`）点"继续"即可，名字不匹配则不行——换 IP 一定要重签重烧。

### 手机访问步骤

1. `https://192.168.99.38/`（注意是 **https**，仍是同一个两页页面：文字 / 图片）；
2. 首次会提示证书不受信任 → 高级 → 继续前往（自签，正常）；
3. 页面标题右侧的 build 标记应与 `/api` 的 `build` 一致。

### 服务端实现与取舍

- 这个 Arduino core 没有 `WiFiServerSecure`，所以 :443 是 `WiFiServer` + 手写 mbedTLS 服务端会话
  （`MBEDTLS_SSL_SRV_C` 在本框架里是开着的）；TLS 1.2 起，自签证书，不校验客户端证书。
- **keep-alive**：一条连接上连续处理请求（最多 50 个；空闲时最多等 30 s，但只要别的客户端在排队就立刻
  让出 accept 槽）；`Connection: close` 时才走原来的"等 120 ms 让 TX 排空再关"路径。
  这条"空闲让位"是 2026-11-30 修 loop 饥饿的关键：以前一个闲置 TLS socket 会把唯一的 accept 槽占住 600 ms，
  页面开着时 `/text`、`/status` 就被拖到数秒。
- 页面全部用同源相对路径（`fetch('/status')`、`fetch('/text')`），HTTPS 页面不会触发混合内容拦截。
- 内存：TLS 会话期间堆 98 KB → ~63 KB（in/out 各 16 KB 缓冲 + 证书解析），`maxalloc` 53 K → 49 K；
  会话关闭后堆回到 98 KB。握手在 loopTask 里跑，实测只剩 1.8 KB 栈，因此
  `platformio.ini` 设了 `-DARDUINO_LOOP_STACK_SIZE=12288`（现剩 ~5.8 KB）。
- 降级：证书/密钥解析或 TLS 初始化失败时 `https:false`，**:80 照常服务**（串口 `[TLS] init failed ...`）。

### 实测数字（ESP32-S3 @240 MHz，Windows/curl/Chrome）

```
[TLS] HTTPS on :443 SAN=IP:192.168.99.38, DNS:p25.local cert=620B key=242B heap=104840 maxalloc=94196
单次握手（/api 的 tls_ms）：739–968 ms      ← 纯软件 P-256，比台式机慢，属于预期
同一连接 20 × GET /status（间隔 100 ms）：总 ~2.9 s，单请求 8–999 ms，平均 80 ms，全部 200
每条都新建 TLS 连接 20 次：              总 21054 ms（单条约 1.05 s，主要耗在握手），全部 200
加速比 7.3×；keep-alive 后页内 RTT 12–27 ms
GET /  34,503 B：https 1.5–2.7 s（含握手；空闲时 1.0–1.5 s），http 0.3–0.8 s；HEAD 同长度，头正常
```

- 连接模型：不再有任何"等下一个请求"的阻塞读——响应后 socket 停放（HTTP 一条 + TLS 一条，TLS 单会话约 50 KB 堆），
  `loop()` 每轮只做一次"有数据才处理"的轮询；首字节等待 2 ms 切片、上限 100 ms，`readLine` 200 ms。
- **已知（不修）**：HTTPS 整页下发（约 28 KB）期间 `loop()` 会被占 1–1.5 s；`tls_failures` 会把 Chrome 提前掐断的
  投机握手（串口 `SSL - The connection indicated an EOF`）也算一次失败，不是服务端故障。

### /api 新增字段

| 字段 | 含义 |
|---|---|
| `https` | :443 是否起来了（证书解析失败时为 `false`，:80 不受影响） |
| `cert_san` | 编译进固件的证书 SAN（由 `tools/gen_cert.sh` 写进 `certs/cert.h`） |
| `tls_ms` | 最近一次成功的 TLS 握手耗时（毫秒） |
| `tls_handshakes` / `tls_failures` | 成功 / 失败的握手计数（失败也包含浏览器提前掐断的投机连接，不代表服务端故障） |
| `mdns` | mDNS 名（`p25.local`）；起不来时为空串 |
| `ip_mode` | `static` / `dhcp` |
| `reset_reason` | 本次启动的原因（`poweron` / `sw` / `panic` / `task_wdt` / `brownout` …），无人值守重启后先看它 |

## 地址与证书（静态 IP / mDNS / DHCP 失配）

HTTPS 证书把地址钉在 SAN 里。2026-11-29 真机就踩到了：一次 DHCP 续租把 `192.168.99.38` 换成
`192.168.99.8`，手机打开 `https://192.168.99.38/` 直接 `ERR_CERT_COMMON_NAME_INVALID`——**这不是自签告警，
没有"继续"按钮**，页面根本打不开。三条规避，建议前两条同时做：

1. **路由器 DHCP 保留**：把 MAC `CC:68:C7:AE:D2:FC` 固定到 .38（零固件改动，最稳）；
2. **固件静态 IP**：`POST /netip` 写 NVS，重启后 `WiFi.config()` 生效，`/status` 的 `ip_mode` 变 `static`；
3. **证书 SAN 多地址**：`tools/gen_cert.sh 192.168.99.38 192.168.99.8 p25.local`（当前仓库的证书就是这三个）。

### 静态 IP

```bash
curl -X POST http://192.168.99.38/netip -H 'Content-Type: application/json' \
  -d '{"ip":"192.168.99.38","mask":"255.255.255.0","gw":"192.168.99.1"}'
# -> {"ok":true,"ip":"192.168.99.38","mask":"255.255.255.0","gw":"192.168.99.1","ip_mode":"static","reboot":true}
#    （响应发出约 0.8 s 后自动重启）

curl -X POST http://192.168.99.38/netip -H 'Content-Type: application/json' -d '{"mode":"dhcp"}'
# -> {"ok":true,"ip_mode":"dhcp","reboot":true}     清除静态地址，回 DHCP
```

- `{"ip":"..."}` 单独给也行：`mask` 默认 `255.255.255.0`、`gw` 默认 `192.168.99.1`。
- 校验：`ip`/`mask`/`gw` 都必须是点分四段、不能是 `0.0.0.0`、`ip != gw`、掩码必须连续（`255.0.255.0` 拒绝）、
  `gw` 必须落在 `ip/mask` 同一子网；否则 `400` 带原因。
- 生效顺序：`WiFi.mode(STA)` → 若 NVS 里有静态地址则 `WiFi.config(ip, gw, mask, gw)` → `WiFi.begin()`；
  NVS 里的值解析不出来时会打印 `[WIFI] stored static address invalid, falling back to DHCP` 并走 DHCP。
- **串口兜底**（静态地址写错、Web 又进不去时）：`netip` 查看当前设定与实际地址、
  `netip dhcp` 清除并重启、`netip 192.168.99.38 255.255.255.0 192.168.99.1` 直接写入并重启。
- `/status` 新增 `ip_mode:"static"|"dhcp"`；`/api` 同样有 `ip_mode` 与 `reset_reason`。

### mDNS（p25.local）

- 连上 STA 后 `MDNS.begin("p25")` 并注册 `_http._tcp:80` / `_https._tcp:443`；`/api` 的 `mdns` 返回 `p25.local`。
- iOS Safari / macOS 用 `https://p25.local/` 正常（证书 SAN 里有 `DNS:p25.local`）；
  **部分 Android 对局域网 `.local` 解析不稳**（或系统关了 mDNS），这类机器用 IP 访问。
- mDNS 起不来只影响域名，不影响 IP；`/api` 的 `mdns` 会是空串。

### 换地址的固定流程

```bash
tools/gen_cert.sh <新IP> [其它IP ...] p25.local   # 重签：旧地址也一并保留最省事
pio run -t upload                                 # certs/cert.h 变了必须重烧
curl -s http://<设备IP>/api | grep cert_san       # 确认 SAN 已包含新地址
```


### 帧数上限与 PSRAM 带宽（实测结论）

`/anim/begin` 的上限是 **100 帧（1.6 MB）**。上传路径只做一次 PSRAM 写入
（`/anim/frame` 把 16 KB 直接读进帧槽，不经过 `reqBuf`），面板只在 `/anim/play` 时动；关键是**帧区在开机时一次性预留**，
`begin` 只在该区域里切帧，不做运行时大块分配——早期版本在运行时分配 1.6 MB 会阻塞 loop() **15 s**，
那是当时上传中途断连/重启的根源。

| 帧数 | 占用 | 实测（build p25-Dec 4 2026-22:06:29） |
|---|---|---|
| 50 | 0.8 MB | begin ~23 ms、上传 50/50 ~3.4 s（67 ms/帧）、播放 12.2 fps、无重启 |
| **100** | 1.6 MB | begin 40–64 ms、上传 100/100 ~7.0 s（~70 ms/帧）、播放 12.5 fps、**连续播放 60 s 无重启**、`/status` 中位 40 ms —— **当前上限** |
| 200 / 300 | 3.3 / 4.9 MB | 未开放（`begin` 直接 413 `frames>max_frames`） |

- `ANIM_MAX_FRAMES = 100`；`/anim/begin` 回 `max_frames` 与 `psram_free`，超限 413
  `{"ok":false,"err":"frames>max_frames","max_frames":100}`；
- `/status` 与 `/anim/status` 都带 `psram_free`；播放帧率封顶 12 fps（保证播放中 HTTP 仍 <100 ms）；
- 100 帧 @12 fps ≈ 8 秒动画。**已知风险**：一版中间构建（22:04:22）在 100 帧上传时出现过 `poweron` 复位
  （供电峰值，非 panic）；供电改造（粗线共地 + 面板输入端 1000 µF）未做前，长时连续播放建议保守用 50 帧。


## WiFi 烧录 /update（双 app 分区 + 浏览器 OTA）

分区表 `partitions.csv`（16 MB，无重叠、16 字节对齐）：

| 名称 | 类型 | 子类型 | 偏移 | 大小 | 说明 |
|---|---|---|---|---|---|
| nvs | data | nvs | 0x9000 | 0x5000 | 配置（WiFi/静态 IP/亮度等） |
| otadata | data | ota | 0xE000 | 0x2000 | 双槽选择 |
| app0 | app | ota_0 | 0x10000 | 0x280000 | 应用槽 0（2.5 MB，固件 ~1.11 MB） |
| app1 | app | ota_1 | 0x290000 | 0x280000 | 应用槽 1（2.5 MB） |
| font | data | spiffs | 0x510000 | 0xC0000 | 字库（768 KB，新地址） |
| spiffs | data | spiffs | 0x5D0000 | 0xA00000 | 9.5 MB，暂未使用 |
| coredump | data | coredump | 0xFD0000 | 0x10000 | 核心转储 |

**一次性 USB 烧录**（从旧单 app 分区表切换过来时必须做）：`pio run -t upload`（bootloader + 新分区表 + app0）
→ `python -m esptool --chip esp32s3 --port COM4 --baud 921600 write_flash 0x510000 font.bin`（新字库位置；旧 `0x610000` 作废）。
之后换固件只走 OTA，不再插线。

接口（复用现有 80 端口 HTTP 服务，独立路由，不依赖主页面）：

| 接口 | 说明 |
|---|---|
| `GET /update` | 自包含单页（HTML/CSS/JS 内联）：当前 build、运行槽、备用槽大小、选 `firmware.bin`（只收 `.bin`）、上传进度条、成功后轮询直到 build 变化、失败显示服务端 JSON 原文 |
| `GET /update/info` | `{"ok":true,"build":"p25-Dec  5 …","running_slot":"app0","next_slot":"app1","next_size":2621440,"apps":[{"name":"app0","size":…,"state":"running"},{"name":"app1","size":…,"state":"empty"}],"uploading":false}` |
| `POST /update/upload` | `Content-Type: application/octet-stream` + `Content-Length`；边收边写进备用槽（每次 ≤4 KB，单缓冲） |

行为：
- 预检：页面本地查首字节 `0xE9`、大小 ≤ 备用槽；服务端无长度/0 → 400 `missing_content_length`；`> 备用槽` → **413** `{"ok":false,"error":"too_large","fw":N,"slot":M}` 且不 `esp_ota_begin`；
- `esp_ota_begin(next, OTA_WITH_SEQUENTIAL_WRITES)` → 循环读 body → `esp_ota_write` → 每块 `esp_task_wdt_reset()`；
- 约 10 s 无数据/长度不足 → `esp_ota_abort`，不动 boot 分区；`esp_ota_end` 校验失败 → **422** `image_invalid`（不再 abort）；
- 只有成功才 `esp_ota_set_boot_partition(next)`，回 `{"ok":true,"slot":"app1","bytes":N,"reboot_in_ms":800}`，800 ms 后 `esp_restart()`；
- 错误 JSON 统一 `{"ok":false,"error":"too_large|image_invalid|write_failed|no_space|timeout|missing_content_length|busy|set_boot_failed",...}`；
- 不写 NVS（WiFi/静态 IP 保留）、不碰 font/spiffs；上传期间其它请求排队（单任务 httpd，第二个上传请求回 503 `busy`）；
- 新固件从新槽启动后正常起；`/api` 的 build 与页面显示的 build 都取 `PAGE_BUILD`。

PC 端脚本：`python tools/ota_push.py --host 192.168.99.38 --file .pio/build/esp32-s3-devkitc-1/firmware.bin`
（`--host` 默认 `192.168.99.38`，打印进度和响应；支持 `--timeout`）。

curl 例子：
```bash
curl -s http://192.168.99.38/update/info
curl -X POST --data-binary @.pio/build/esp32-s3-devkitc-1/firmware.bin \
     -H 'Content-Type: application/octet-stream' http://192.168.99.38/update/upload
```

## 重启（POST /reboot + 顶部全局条「重启」按钮）

- 固件：`POST /reboot`（无 body）→ 立刻回 `{"ok":true,"reboot_in_ms":800}`，把 `rebootAt = millis() + 800` 交给 loop 里现成的定时重启（与 `/netip` 同一套，`loop()` 到点 `esp_restart()`）；重复调用幂等（重新排期 800 ms）。不写 NVS、不动其它状态。
- 重启后：回到待机滚本机 IP；NVS/WiFi/静态 IP/亮度配置保留；RAM 里的帧池（`/anim`）、通知队列、状态机、`blankHold` 全部清空，页面需要重新上传图片/动图。
- 网页：顶部固定全局条 `#gbar`（亮度/提升/黑屏/停止/重启 同排）加「重启」按钮 `#breboot`；点击先 `confirm('确认重启设备？')`，取消什么都不做；确认后 `POST /reboot`，状态区显示「设备重启中…」，每 2 s 轮询 `/api`，等 uptime 变小或期间断连后重新出现即提示「已重启（build）」（同时刷新 `powerTick` 状态行），期间按钮禁用防重复；失败显示 HTTP 错误原文；90 次轮询（~3 分钟）仍未恢复则提示超时并恢复按钮。
- `/api` 的 `routes` 列表已加入 `/reboot`。

## 功耗与亮度

### 公式

```
I ≈ I_full × (frame_mean / 255) × (eff_bright / 255)          → /status 的 est_mA
```

- `frame_mean`：当前整帧的平均亮度（逐像素 `0.299R+0.587G+0.114B`，5/6/5 展开到 8 位）。
- `eff_bright`：**实际写进 `setBrightness8()` 的绝对值（0..255）**，不是"相对 user 的百分比"。
  它含 AGC 的 8 帧滑动平均，并且**永远 ≤ `bright`**：暗画面只会让它等于 `bright`，亮画面才往下压；
  一旦 `bright` 被调低，滑动窗口立即作废、`eff_bright` 当帧就跟着降（降是立刻的，只有升才平滑）。
  所以看到 `bright=255` 时 `eff=153` 是对的，看到 `eff > bright` 属于 bug（已修，见 `applyBrightness()` 里的窗口重置）。
- `I_full`（= `i_full_mA`）：**"全白像素 + 亮度 255"的电流**，默认按 **7000 mA** 计。这是一个**工程估值 + 可校准参数**，
  用 `ical <mA>` 写进 NVS。

### 亮度上限（cap）与临时提升（boost）

- `cap` 单位 0..255，**默认 128（50%）**，存 NVS，重启保持。设理由：纯白整帧在亮度 255 时 5 V 峰值会把板子拉到 brownout。
- `POST /bright?n=<0..255>`：`n > cap` 直接 **400** `bright exceeds cap 128, use /boost`（不静默截断）；`n ≤ cap` 生效。
- `POST /boost {"seconds":60,"cap":255}`：临时把 cap 提到 255，`seconds`（默认 60，上限 600）到期自动回落，
  回落时若当前亮度高于 cap 会被一起压回。`POST /boost {"cancel":true}` 立即回落。
- 串口：`cap [0..255]`（设并保存）、`boost [s|off]`、`ical [mA]`、`pwr [0..100]`（AGC 预算）、`bright <n>`（同样受 cap 限制）。
- `/status` 相关字段：`cap`、`boost_left_s`、`frame_mean`、`eff_bright`、`est_mA`、`i_full_mA`、`agc_budget`。

### 电流估算表（I_full = 7 A，5 V 供电）

| 画面 | 平均亮度 | 亮度 50%（cap=128） | 亮度 100%（255） |
|---|---|---|---|
| 全黑 | 0 | ≈0 A | ≈0 A |
| 纯文字（少量笔画） | ~30/255 | ≈0.4 A | ≈0.8 A |
| 一般照片 | ~110/255 | ≈1.6 A | ≈3.2 A |
| 深色照片 | ~60/255 | ≈0.9 A | ≈1.8 A |
| 纯白整屏 | 255 | ≈3.5 A | ≈7.0 A |

> `cap=128` 时上表右列取不到：`/bright` 会 400，要 `POST /boost` 才允许到 255。
> 另外 AGC 预算 60% 会让白帧的实际 `eff` 停在 153，于是白帧稳态是 **≈4.2 A**（`est_mA=4200`）而不是 7.0 A。

线性模型；BCM 低位占空比与驱动 IC 的效率会带来非线性，**实测偏差约 ±20%**。
（表里的"亮度 50%"指 cap=128 时的上限；AGC 还会在亮画面上再压 `eff`，所以实测往往低于表值。）

### 实测校准

1. 5 V 电源与面板之间串一颗电流表（或直流钳表）；
2. 显示纯白整帧、把亮度提到 255（`boost` + `bright 255`，或 `cap 255`）；
3. 读电流 `X mA`，串口发 `ical X`（存 NVS）；
4. 之后 `est_mA` 就按你板子的真实特性走。

参考：本板 `pwr 100`（关掉 AGC）+ 白帧@255 实测 `est=7000mA`；`pwr 60` 时同一帧 `eff=153` → `est=4200mA`
——这正是 AGC 压下来的那部分，不是估算误差。

## 页面布局（一屏放下）

三个页面共用一套外壳：`body{height:100vh;display:flex;flex-direction:column;overflow:hidden}`

- `<header>`（固定，不滚）：第一行标题 + 两页导航（文字 / 图片）；第二行是**当前页的主操作按钮**（`.acts` 三列 grid，图片页两列），
  `showView()` 同时切换 `#act-text/#act-image`（律动页已移除）；
- `<main id="main">`（唯一可滚区域，默认无滚动条）；
- `<footer>` 一行小字。

压制手法：表单两列 `.grid2`、字号 12-13px、`textarea` 30px、次要参数收进 `<details class="adv">`
（停留/字号/滚动循环/行距/最多行/横向滚动，图片页的块/级/抖动/反色/亮度/对比/duo 配色）、预览画布固定 256×128
（`@media (max-height:600px)` 缩到 192×96，只缩不放）、图片视窗 `max-height:38vh` 且 `width:min(100%,76vh)` 保 2:1。

`pageCheck()` 在切页/resize 时把 `documentElement.scrollHeight`、`main.scrollHeight/clientHeight` 记进 `window.__page`，
超出 4px 就 `console.warn('[page] …')`。

无头 Chrome 实测（页面高度 / 主按钮 top）：

| 视口 | 文字页溢出 | 图片页溢出 | 主按钮 top | 视口/3 |
|---|---|---|---|---|
| 390×844 | 0 | 0 | 38 | 281 |
| 360×640 | 0 | 0 | 53 | 213 |
| 320×568 | 0 | 0 | 38 | 189 |

## 亮度 AGC（防 brownout）

纯白整帧 @ brightness 255 实测会 brownout 重启（5 V 供电峰值 2–4 A）。固件按**亮度预算**限流：

- 每帧上屏后计算 128×64 帧的平均亮度 `Lm`：逐像素 `0.299R+0.587G+0.114B`，R/G/B 用 5/6/5 展开到 8 位
  （与 `style=raw` 同一套展开规则）；文本帧用绘制时的"点亮像素计数"统计，背景按黑计。
- `load = (Lm/255) * (user_bright/255)`；预算 `budget` 默认 **0.60**：
  `eff = user_bright * budget / load`（当 `load > budget`），否则 `eff = user_bright`。
- 对 `eff` 做 **8 帧滑动平均**后再 `setBrightness8()`，避免真实照片出现忽亮忽暗的跳变。
- `/status` 增加 `frame_mean`、`eff_bright`、`agc_budget`；串口限速 1 次/秒打 `[PWR] mean=… user=… eff=… budget=…%`。
- 串口 `pwr` 查看当前预算与状态，`pwr <0..100>` 修改（立即生效）。
- 覆盖路径：`/image`、`/pixel`（含 `style=raw`）、`/text`、`/notify`、`/marquee`、纵向滑动——都在画面画完后统一走 AGC。

实测（user_bright=255）：
| 画面 | frame_mean | eff | 结果 |
|------|-----------|-----|------|
| 纯白整帧 ×100 | 255 | **153** | 100/100 成功，uptime 19104→46091 单调，**无重启** |
| 纯黑整帧 ×10 | 0 | 255 | 全成功，eff 收敛回 255 |
| 亮照片渐变 ×10 | 200 | 195 | 与公式 `255*0.6/(200/255)=195` 一致 |
| 文字帧 ×10 | 9 | 255 | 文字负载低，回满亮度 |

### 复位面包屑（RTC_NOINIT）

```c
struct RtcCrumb {
  uint32_t magic;       /* 0x50323543 */
  uint32_t reason;      /* 本次启动看到的 esp_reset_reason() */
  uint32_t uptime, heap, maxalloc, requests, mode;
  char     last[24];    /* 最后一条 HTTP 路径 */
};
RTC_NOINIT_ATTR static RtcCrumb crumb;
```
每 **2 s** 与**每个请求后**各写一次；开机校验魔数后打印 `[RST] previous run: uptime=… heap=… maxalloc=… requests=… mode=… last=…`，
随后清魔数重新布防（不会重复打印旧数据）。实测跨 `reboot` 输出：
`[RST] reason=3 SW (esp_restart)` / `[RST] rtc_get_reset_reason()=12` /
`[RST] previous run: uptime=15449 ms heap=122048 maxalloc=110580 requests=3 mode=0 last=/status`。

### 供电压测 `powertest`

整屏纯白 + `brightness=255`，持续 60 s，每 5 s 打印 `[PWR] t=<秒> heap=… maxalloc=… uptime=…`。
实测一轮：uptime 21003→76003 单调、heap 124816→123336、maxalloc 恒 114676、**无复位**，结束打 `[PWR] done, no reset during 60 s`。
注意：`powertest` 期间 `loop()` 被占用 **60 s**，HTTP 会超时（压测期间不要同时发包）；面包屑仍在每 5 s 更新。


## 4. 烧录

```bash
pio run                 # 编译
pio run -t upload       # 烧到 COM4（platformio.ini 里已固定 upload_port / monitor_port）
```

串口 115200。`tools/serial_capture.py COM4 20` 可硬复位并抓 20 s 日志，支持 `命令@秒` 定时发送。

## 附：串口命令

`status`(s) / `pins`(g) / `replay`(p) / `demo` / `border <1..4>` / `b1`..`b4` / `bcmp`（8 步边框对比：每步同画面只改一个变量，8 s 一步循环，任意串口字符停在当前步）/ `label` / `red` / `white` / `black` /
`geom <1..4>` / `next` / `bright <0..255>` / `clock <8|10|16>` / `phase <0|1>` /
`depth <2..12>` / `latch <0..8>` / `refresh <30..240>` / `driver <1..6|名称>` / `help`

开机**直接**停在 2px 蓝边框（无序列、无循环）；`replay` 才跑验收序列（红/绿/蓝 → 8 色彩条 → 水平渐变 → 文字 → label → 2px 边框）；
`demo` 打开彩条/渐变/文字每 3 s 循环。

## 验收证据

见 `docs/ACCEPTANCE.md`：启动日志、curl 实测返回、字库写入校验、压力测试延迟统计、当前限制。

## 依赖

- `mrfaptastic/ESP32 HUB75 LED MATRIX PANEL DMA Display` **3.1.3**
- `adafruit/Adafruit GFX Library` **2.0.0**（含 Adafruit BusIO 1.17.4）——3.1.3 的头文件硬引用
  `Adafruit_GFX.h`，不加这个库编译会直接失败
- platform `espressif32` 7.1.3（framework-arduinoespressif32 4.20017.260907，toolchain-xtensa-esp32s3 8.4.0）
