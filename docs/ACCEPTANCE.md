# 验收证据（M1–M3）

日期：2026-11-29　板子：ESP32-S3 N16R8 / COM4　面板：P2.5-12864-S23-V4.4
定版显示参数：128×64、1/32 扫描、E=GPIO11、SHIFTREG、10 MHz、clkphase=1、depth=8、latch_blanking=8、双缓冲、refresh≥60 Hz
网络：STA `ssid=BBC`，板子 `192.168.99.38`，PC `192.168.99.20`，RSSI −16…−26 dBm

## 1. 启动日志（串口 115200，硬复位）

```
=== P2.5 HUB75 panel test ===
chip=ESP32-S3 rev=0 cores=2
flash=16 MB  psram=8198 KB
[PIN] R1=4 G1=5 B1=6 R2=7 G2=15 B2=16 A=18 B=8 C=17 D=10 E=11 CLK=14 LAT=12 OE=13
[PIN] no conflict with flash/PSRAM/USB/strapping, no duplicate
[OK ] display 128x64 up, free heap=189192
[FONT] partition ok, 262144 bytes at 0x610000
[CFG] 1/4  128x64  1x128x64 1/32 scan (E driven)  => display 128x64 px
[CFG] brightness=60 clkphase=1 clk=10MHz driver=SHIFTREG depth=8 latch=8 refresh>=60Hz
[WIFI] STA connected ssid=BBC ip=192.168.99.38 rssi=-20
[HTTP] server on port 80
[BOOT] 2px border on screen, brightness=60; content API ready
```

## 2. M1 接口（curl 实测）

```
$ curl http://192.168.99.38/status
{"mode":"STA","ip":"192.168.99.38","ssid":"BBC","rssi":-23,"bright":60,"clock":"10MHz",
 "depth":8,"latch":8,"width":128,"height":64,"heap":147492,"uptime_ms":16965}

$ curl -X POST "http://192.168.99.38/bright?n=120"
bright=120                                   [http=200]

$ curl -s -X POST -F "img=@img.rgb565;type=application/octet-stream" http://192.168.99.38/image
ok 16384                                     [http=200 time=0.157s]

$ curl -X POST http://192.168.99.38/clear
cleared                                      [http=200]

$ curl http://192.168.99.38/            # 手机网页
bytes=2184 http=200
<title>P2.5 屏</title>
```

HTTP 层已从 ESP32 WebServer 换成自写极简服务器（按 Content-Length 读原始字节），raw 与 multipart 都收：

```
$ curl -X POST --data-binary @img.rgb565 -H "Content-Type: application/octet-stream" http://192.168.99.38/image
ok 16384                                     [http=200 t=0.23s]
$ curl -F "img=@img.rgb565" http://192.168.99.38/image
ok 16384                                     [http=200]
$ 16383 字节 -> need 16384 bytes, got 16383  [400]
$ 16385 字节 -> need 16384 bytes, got 16386  [400]
```

四张图（纯色/半红半蓝/棋盘/渐变）各 25 次 `POST /image`（**修复前**的 WebServer + 上传回调版本；
测试方式：Python `subprocess` 逐条调用 `curl -F`，每条之间 `time.sleep(0.05)`，无重试）：

```
solid    ok=25 fail=0
half     ok=25 fail=0
checker  ok=25 fail=0
gradient ok=25 fail=0
TOTAL ok=100 fail=0
latency ms: min=129 median=202 p95=396 max=1965
status after: rssi=-19 heap=145380 uptime_ms=47444
```

WiFi 与 LCD_CAM DMA 共存压力测试（早期 40 次一轮，**修复前**版本；逐条 curl、间隔 150 ms、无重试）：

```
POST /image x40 -> ok=40 fail=0
latency ms: min=147 median=264 max=829
status after load: {"rssi":-18,"heap":144232,"uptime_ms":39131}   # 无重启、无掉线
```

## 3. M2 中文点阵

字库：`tools/gen_font.py` → `font.bin` 261,696 B（7445 字形，8178 槽 × 32 B）+ `src/gb_table.h`（7445 对）。
写入：`python -m esptool --chip esp32s3 --port COM4 --baud 921600 write_flash 0x610000 font.bin` → `Hash of data verified.`

串口渲染与映射：

```
>>> text 中文点阵测试 123，ABC。
[TEXT] static 26 bytes, colour=0xFFFF align=0 x=0 y=0
[TEXT] map U+4E2D=0xD6D0 U+6587=0xCEC4 U+70B9=0xB5E3 U+9635=0xD5F3 U+6D4B=0xB2E2 U+8BD5=0xCAD4  =20 1=31

>>> text 第二段覆盖 OK
[TEXT] map U+7B2C=0xB5DA U+4E8C=0xB6FE U+6BB5=0xB6CE U+8986=0xB8B2 U+76D6=0xB8C7  =20 O=4F K=4B
```

HTTP 中文两段（第二段覆盖第一段）与滚动：

```
$ curl -X POST -H "Content-Type: application/json" \
    --data '{"text":"中文点阵，测试 123！","color":"#ffffff","align":"left"}' http://192.168.99.38/text
ok  [200]
$ curl -X POST -H "Content-Type: application/json" \
    --data '{"text":"第二段覆盖 OK","color":"#00ff00","align":"center","y":24}' http://192.168.99.38/text
ok  [200]
$ curl -X POST -H "Content-Type: application/json" \
    --data '{"text":"滚动测试 0123，混排","color":"#00ffff","y":24,"scroll":true}' http://192.168.99.38/text
ok  [200]
[TEXT] scroll x=25 total=142 avg=27 ms/frame      # 1 px/帧，≈37 fps
```

另外：owner 自己的客户端在联调期间连续推送 `测试 0601…0609`（绿色 `0x07E0`），全部 `[TEXT]` 正常解析，无重启。

## 4. 稳定性：崩溃、根因、修复后的复现步骤与实测数字

### 复现方法（第三方照此可重跑）

```
环境      PC 192.168.99.20 (Windows) -> 板子 192.168.99.38 (STA, ssid=BBC)
生成一张图 python tools/gen_img.py _m.bin gradient        # 16384 B, RGB565 LE
单张命令   curl -s -m 12 -o NUL -w "%{http_code}" -F "img=@_m.bin" http://192.168.99.38/image
串行驱动   Python subprocess 逐条调用上面这条 curl；无重试；间隔见各组参数
观察点     GET /status 的 uptime_ms / heap；串口 [HTTP] 行里的 heap=/maxblk=；[RST] 行
```

### 修复前（ESP32 WebServer + upload 回调）

- 张工实测：multipart、间隔 200 ms、30 张，**第 24 张 `ConnectionReset(10054)`，设备重启**（uptime 76267 → 8138）。
- 我方同版本短序列：40 张（间隔 150 ms）= 40/40；100 张（间隔 50 ms）= 100/100。未触发 ≠ 稳定。
- 根因：该版本每张都为大二进制体分配一个 `String`，连续请求后堆碎片化 → 崩溃/重启。

### 修复后（自写最小 HTTP：按 Content-Length 直读一次性分配的 18 KB 固定缓冲）

| 组 | 张数 | 间隔 | 成功率 | 耗时 | uptime | heap |
|----|------|------|--------|------|--------|------|
| A | 200 | 100 ms | 200/200 | 53 s | 19277 → 66042（单调，无回落） | 147856 → 146800，样本 147392/147376/147408 有回升 |
| B | 400 | 无 | 400/400 | 65 s | 81374 → 139698（单调） | 147172 → 146500，区间 145892…147408 波动 |
| C | 50 | 50 ms + 串口采样 | 50/50 | — | — | 含 PSRAM 的 8BIT 空闲 8,489,751…8,500,739；`maxblk` 全程恒为 **8,257,524 B**（未碎片化） |

A 组延迟分布（ms）：min 94 / median 127 / p95 166 / max 2413。
整段日志里 `[RST]` 只出现 1 次，即烧写后的 `[RST] reason=1 POWERON`；压测期间无新 `[RST]`、无 `Guru Meditation`、无 `assert`、无 WDT。

heap 解读（不写"无泄漏"这种结论）：A 组 200 张净变化 −1056 B、B 组 400 张净变化 −672 B，且序列中出现回升（147392→147376→147408），
更符合分配抖动/碎片而不是每张固定泄漏；累计 1000 张上传未重启。


### 独立复测（张工，当前版本）

```
环境 PC 192.168.99.20 -> 板子 192.168.99.38, multipart 16384 B/张, 间隔 100 ms, 单客户端, 无重试
before: uptime=155584 heap=146596
#50  ok=50  uptime=183776 heap=145040
#100 ok=100 uptime=202646 heap=145048
#150 ok=150 uptime=218439 heap=145612
#200 ok=200 uptime=236585 heap=145248
TOTAL ok=200 fail=0 reboots=0 median=196ms p95=854ms max=2582ms
bright?n=90 -> 90, bright?n=60 -> 60
```

### 补充（诊断与零分配改造之后）

- 设备侧单请求耗时（串口 `[HTTP]` 行）在 400 张里：min 52 / median 88 / p95 95 / max 95 ms —— **设备从不超时**；
  客户端看到的 2–7 s 属于 TCP 连接层（新连接 + 重传），不是处理阻塞。
- 改造：HTTP 热路径零 `String`（定长缓冲 + 直读），每请求零动态分配；`/status` 增加 `maxalloc` 字段。
- 加复位留痕：`[RST] reason=<n> <名字>` + `[RST] last run before this boot: uptime=… heap=… maxalloc=… requests=…`（RTC_NOINIT）。
  已用串口 `reboot` 验证链路：得到 `[RST] reason=3 SW (esp_restart)` + 上一轮 uptime/heap/requests。
- 零分配版本的连发结果：
  400 张 @100ms → 400/400，uptime 单调（18997→155425 那次运行的采样），`maxalloc` 在 131060/135156 间跳变；
  300 张 @100ms → 300/300，uptime 单调（30479→134913），heap 143468→141144（有回升，非严格单调）。
- 测试口径勘误：此前用 `curl -o /dev/null` 在 Windows 上会写入失败（curl 退出码 23、统计为 0 字节），
  曾误判为"服务端未发 body"；改用 `-o NUL` 与裸 socket 客户端复核，响应完整（`GET /` = 2963 B、`/status` = 181 B）。

### 没有测到的项（明确留白）

- 多客户端并发（实现是单连接一次请求，未测并发）。
- body > 18 KB（设计上直接回 `413 payload too large`，未做压力验证）。
- AP 模式（`P25-Panel`）下的上传压测，本次全部在 STA 上做。
- 弱信号（rssi < −70 dBm）、AP 游离/重连过程中的上传。
- M3 页面的手机真机操作（需要 owner 用手机打开 `http://192.168.99.38/`）。

## 4b. 内容功能 A/B/C（实测）

```
A 滚动速度校准（串口 [TEXT] scroll 行）: 请求 20 ms/px -> 20.0；60 -> 60.2；200 -> 200.0
A loop=false: speed=120 loop=0 被解析并生效（日志 [TEXT] scroll ... loop=0）
B 排版: 16 行 + max_lines=4 -> [TEXT] vscroll 16 lines lineH=16 speed=60ms loop=1
        25 行 + max_lines=3 + lineH=18 -> vscroll 25 lines lineH=18 speed=30ms loop=1
        2 行  + max_lines=4 -> [TEXT] layout 2 lines fit, static
C 页面: GET / = 4832 B；含 滚动/速度/循环/行距/最多行/亮度/三个预设按钮；内联 JS node --check rc=0
接口冒烟: /status 200, / 200, /clear 200, /bright 200, /text 200, /image 200（raw 16384）
脚本: tools/push_text.py 'ok HTTP 200' 83 ms；tools/push_image.py 'ok HTTP 200 ok 16384' 589 ms
```



`GET /` 2184 B 内联 HTML；HTML 标签闭合校验通过、内联 JS `node --check` 退出码 0；页面无任何外部依赖。
真机截图：**待 owner 用手机打开 `http://192.168.99.38/` 后补充**（板子在自己的 AP 模式下是 `http://192.168.4.1/`，SSID `P25-Panel` / `12345678`）。

## 4c. 通知队列 / 滚动 / idle（第一批实测）

```
POST /idle   {"text":"P2.5 ready"}                                   -> {"ok":true,"idle_len":10}  [200]
POST /notify {"text":"通知一：测试中文换行 ABC 123","hold_ms":1500}     -> {"queued":true,"len":1,"dropped":0}
POST /notify 第 2..8 条                                               -> len 2..8, dropped=0
POST /notify 第 9 条                                                  -> {"queued":true,"len":8,"dropped":1}   （满则丢最旧）
/status（通知期间）                                                    -> mode=notify queue=1；hold 到期 -> mode=idle queue=0
POST /marquee {"text":"滚动字幕 ABC 12345，结束","speed_px":4,"loop":false} -> {"marquee":true,"speed_px":4,"loop":false}
/status（滚动期间）                                                    -> mode=marquee；播完 -> mode=idle
POST /stop                                                           -> {"ok":true,"mode":"idle"}；随后 /status mode=idle
POST /notify {"color":"#fff"}（缺 text）                               -> 400 missing "text"
```

换行规则实测（串口 `wrap <text>` 打印每行像素宽与内容；面板宽 128 px）：

```
[WRAP] line0 px=122 text=通知测试：THIS is
[WRAP] line1 px=102 text= a long ASCIIWORD
[WRAP] line2 px=122 text= mixed 中文，换行
[WRAP] line3 px=128 text=不能把英文单词拆
[WRAP] line4 px=32  text=开。
```

每行 ≤128 px、`ASCIIWORD` 未被拆开、行首无标点、文本完整。

## 4d. 第二批（网页控件 / 脚本 / 速查）

```
GET /                      -> 6179 B，含 通知/滚动/idle/静态文本/亮度 五个区块；内联 JS node --check rc=0
tools/push_notify.py --text "脚本通知：中文测试 ABC" --colour "#00ff88" --hold-ms 1500
  -> ok HTTP 200 {"queued":true,"len":1,"dropped":0} in 117 ms
tools/push_marquee.py --text "脚本滚动 ABC 123" --speed-px 4
  -> ok HTTP 200 {"marquee":true,"speed_px":4,"loop":true} in 441 ms
tools/push_marquee.py --stop
  -> ok HTTP 200 {"ok":true,"mode":"idle"} in 302 ms
```

## 4e. GBK 字库 / 缺字 / 截断（花字修复）

```
分区：font, data, spiffs, 0x610000, 0xC0000   (768 KiB)；spiffs -> 0x6D0000, 0x920000
font.bin：770,112 B（24,066 槽 × 32 B，GBK；idx=(lead-0x81)*191+(trail-0x40)）；src/gbk_table.h：21,791 对
fontcheck 自检（串口 ASCII art）：
  [FONT] char U+4E2D gbk=D6D0 slot=16379    -> 16 行点阵为「中」字形（# / . 可读）
  [FONT] char U+901A gbk=CDA8 slot=14620
  [FONT] char U+5BB6 gbk=BCD2 slot=11415
烧写：pio run -t upload（app+分区表）→ esptool write_flash 0x610000 font.bin（Hash verified）

POST /text {"text":"啰𠮷😀 ABC 中文"}      -> {"ok":true,"missing":2,"clipped":false,"lines":1}
POST /text {"text":"繁體字測試：臺灣、龍、鎔"} -> {"ok":true,"missing":0,"clipped":false,"lines":2}
POST /text {"text":"通知：开会 10:30 请准时参加"} -> {"ok":true,"missing":0,"clipped":false,"lines":2}
POST /text {"text":"很长的文本 "x30}       -> {"ok":true,"missing":0,"clipped":true,"lines":23}
POST /text {"text":"\u4f60\u597d \u6d4b\u8bd5"} -> {"ok":true,"missing":0,...}   （\uXXXX 生效）
POST /notify {"text":"啰𠮷😀","hold_ms":800}
  -> {"queued":true,"len":1,"dropped":0,"missing":2,"clipped":false,"lines":1}
串口：[FONT] missing U+20BB7 / U+1F600（代理对已合并为单码位）
连发 20 条 /notify：20/20 成功，无重启
```

## 4f. 图片第一批（网页 canvas + img2rgb565.py）

```
GET /            -> 10576 B，含「图片」区块（file/fit/dither/invert/brightness/预览/发送）；内联 JS node --check rc=0
tools/img2rgb565.py --in test512.png --out f.rgb565 --fit {contain,cover,stretch} --post
  -> 16384 bytes each; posted HTTP 200 "ok 16384"（310 / 505 / 395 ms）
--dither  -> 16384 B, posted 200 (321 ms)
--brightness 40 --invert -> 16384 B, posted 200 (510 ms)
打包自校验：帧解回 RGBA 与缩放源图逐像素比，最大通道误差 4/255（5-6-5 量化 ±8 内）
```

## 4g. POST /pixel（方案 B）

```
尺寸：256x128 = 65,536 B（RGB565 小端）；128x64 = 16,384 B
请求缓冲：67,584 B 一次性分配（PSRAM），单飞
超限：body > 65,536 -> 413 payload too large；长度与 size 不符 -> 400 并回报应有/实收

哈希矩阵（FNV-1a of final 128x64 frame）
size      image    photo        pixel        mono         duo
256x128   grad     E14B99C5     05514C75     131BD8CF     157CE117
256x128   checker  DA44BDC5     A6910BC5     DA44BDC5     B8A4BDC5
128x64    grad     E14B99C5     05514C75     131BD8CF     157CE117
128x64    checker  20A0BDC5     FBFB63C5     20A0BDC5     AF20BDC5
同参数两次 -> 相同哈希（0x05514C75）

pixelhash（串口）与响应一致：POST style=photo -> hash 0xE14B99C5；pixelhash -> 0xE14B99C5
连发 20 次 /pixel（256x128 与 128x64 交替）：20/20，延迟 min 160 / median 271 / max 1349 ms；
期间 /status 134 ms 返回（非阻塞成立）
```

## 4h. style=raw / duo 回显 / chunked 拒绝

```
随机噪声 256x128（random.seed(7)）
本地复算（同公式）：0x2944036D
设备 style=raw     ：{"style":"raw","blocks":1,"levels":32,"dither":false,"fg":"#FFFFFF","bg":"#000000","hash":"0x2944036D"}
两尺寸一致性：256x128 经 2x2 后与 128x64 原生 grad 同为 0xE14B99C5（此前已验证）

duo 默认       ：fg #FFFFFF bg #000000 -> hash 0xFBCB2BFD
duo fg=%23FF3300&bg=%23000066 -> fg #FF3000 bg #000063 -> hash 0x8893CC25
（裸 FF3300 / 000066 结果相同；应答会回显实际 fg/bg）

chunked 请求：400 "chunked transfer-encoding not supported"；串口 [HTTP] chunked rejected
网页：12,897 B，duo 行有两个取色器 + 提示行（duo 压成两色会丢亮度层次）；内联 JS node --check rc=0
```

## 4i. 手机端加固（缓存头 / 解码稳健性 / 回执字段）

```
$ curl -sI http://192.168.99.38/ | head -7
HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Content-Length: 14772
Cache-Control: no-store, no-cache, must-revalidate, max-age=0
Pragma: no-cache
Expires: 0
Connection: close            # 无 ETag

$ curl -s -o p.html -w "%{http_code} %{size_download}" http://192.168.99.38/
200 14772                    # 页面完整（末尾 </html>），内联 JS node --check rc=0

页面内守卫：createImageBitmap(file) 解码（>4000px 先减半）→ 失败回退 new Image()+objectURL；
发送前 mostlyBlack() 统计亮像素比例，<1% 直接提示「手机解码失败（画面全黑）」且不上传；
回执显示 src/out/style/hash（/pixel 的 JSON 字段直接回显）。

另：调试中发现的真 bug——HTTP 头缓冲从 192 B 扩到 320 B 并用 strnlen 截断写，
否则新加的 6 个缓存头会把头撑到 194 B，snprintf 截断后把 NUL 发进头部（curl 报 "Nul byte in header"）。
```

## 4j. UI 收口为 128×64 + 四风格回归

```
GET / = 14,699 B（chars 14,095），页面无 256x128 字样，处理下拉含 "1:1 原样 (/image)"；JS node --check rc=0

同一张 128x64 渐变（模拟浏览器输出，RGB565 LE）
/image                     -> ok 16384            （位级原样，无哈希返回）
/pixel?size=128x64&style=raw    -> 0x0F65CDC5     （= 该帧 FNV-1a，位级一致）
/pixel?size=128x64&style=photo  -> 0xE14B99C5     （levels=32 量化，故与 /image 不同）
/pixel?size=128x64&style=pixel  -> 0x05514C75     （blocks2 levels6 dither）
/pixel?size=128x64&style=mono   -> 0x131BD8CF
/pixel?size=128x64&style=duo    -> 0x131BD8CF     （默认黑白=mono；自定义色 -> 0x5DC1B346, fg #FF3000 bg #001063）
```

## 4k. 网页三视图 + 可拖动 2:1 裁剪框

```
GET /             -> 200, 15,823 B, view=text,  </html> 闭合, JS node --check rc=0
GET /image.html   -> 200, 15,824 B, view=image, 同上
GET /music.html   -> 200, 15,824 B, view=music, 同上

裁剪数学（把页面里的同一组表达式在 Node 里跑，含极端尺寸）：
512x512   -> x0 y256 w512 h256  ratio 2.00  inside true
2000x300  -> x0 y0   w600 h300  ratio 2.00  inside true
300x2000  -> x0 y1850 w300 h150 ratio 2.00  inside true
128x64    -> x0 y0   w128 h64   ratio 2.00  inside true
4000x4000 -> x0 y2000 w4000 h2000 ratio 2.00 inside true
101x37    -> x0 y0   w74 h37    ratio 2.00  inside true
（拖出边界后再 clamp 仍满足 2:1 且在源图内）
```

## 4l. 字号 1×/2×/3×

```
text "八个中文字测试好"
 size=1 -> {"ok":true,"size":1,"cols":8,"lines":1,"missing":0,"clipped":false,"hash":"0x5B805F32"}
 size=2 -> {"ok":true,"size":2,"cols":4,"lines":2,"missing":0,"clipped":false,"hash":"0x2C0AC472"}
 size=2 -> {"ok":true,"size":2,"cols":4,"lines":2,"missing":0,"clipped":false,"hash":"0x2C0AC472"}   （同参数稳定）
text "一二三四五六"
 size=3 -> {"ok":true,"size":3,"cols":2,"lines":3,"missing":0,"clipped":true,"hash":"0xCC743DC9"}   （3*48=144>64，超出部分不画）
notify size=2 -> {"queued":true,...,"size":2,"cols":4,"missing":0,"clipped":false,"lines":1}
size=9 -> 400 "size must be 1..3"

页面 wrapLines() 与设备一致（Node 跑页面里的同一个函数）：
 sz=1 "八个中文字测试好" -> 1 行；sz=2 -> ["八个中文","字测试好"]；sz=3 "一二三四五六" -> ["一二","三四","五六"]
GET / = 18,523 B，含 字号三档 + 128x64 预览画布；JS node --check rc=0
```

## 4m. 三页路由 200（修"图片按钮没反应"）

```
$ for p in / /text.html /image.html /music.html; do curl -s -o NUL -w "$p %{http_code} %{size_download}B" …; done
/            200 19452B   view=text
/text.html   200 19452B   view=text
/image.html  200 19453B   view=image
/music.html  200 19453B   view=music
（同一外壳：仅首屏标记不同，差 1 字节；均 </html> 闭合、含 pushState、JS node --check rc=0）

导航不再依赖服务端路由：nav 点击 preventDefault + history.pushState + showView()；
popstate 反查路径（/ -> text、/text.html -> text、/image.html -> image、/music.html -> music、未知 -> text，Node 复跑一致）；
页面加载后对四个路由各发一次 HEAD 自检，异常时顶部红字提示。
```

## 4n. 选框 UX（初始 75% / 按钮 / 边界提示 / touch-action）

```
初始选框 = 最大 2:1 矩形的 75%，居中，宽度取偶数使 h=w/2 精确（Node 跑同一表达式）：
512x512   -> 384x192 ratio 2.000 at 64,160   slackX=128 slackY=320
2000x300  -> 450x225 ratio 2.000 at 775,38   slackX=1550
4000x3000 -> 3000x1500 ratio 2.000 at 500,750
128x64    -> 96x48  ratio 2.000 at 16,8      （原图恰好 2:1 时仍留 25% 余量）
100x1000  -> 74x37  ratio 2.000 at 13,482
123x57    -> 86x43  ratio 2.000 at 19,7
全部 inside=true、bad=0

页面 GET /image.html = 21,705 B；含 cropFit/cropMax/cropCenter/flashEdge/pointercancel；
#box CSS 含 touch-action:none（已确认，不再只挂在 #wrap 上）；#wrap 含 overscroll-behavior:contain；
内联 JS node --check rc=0
```

## 4o. 图片页重设计（固定 2:1 视窗 + 拖图/捏合）

```
GET /image.html -> 200, 22,265 B，</html> 闭合，内联 JS node --check rc=0
含 id="vp" / aspect-ratio:2/1 / computeCrop / coverScale / clampView / wheel / dblclick /
   setOneToOne / id="zoom" / pointercancel；旧的 #box 拖框已移除

数学自检（页面同一套表达式，视窗 640x320）：
512x512    fit crop 512.0x256.0  3x 170.7x85.3   ratio2:1 inside covers
4000x3000  fit 4000x2000         3x 1333.3x666.7 同上
128x64     fit 128x64            3x 42.7x21.3    同上
100x1000   fit 100x50            3x 33.3x16.7    同上
3000x1000  fit 2000x1000         3x 666.7x333.3  同上
bad cases: 0（含把 tx/ty 推到 9999/-9999 后 clamp）
```

## 4p. 面包屑 / brownout / powertest

```
开机两行（真实输出）：
[RST] reason=3 SW (esp_restart)
[RST] rtc_get_reset_reason()=12
[RST] brownout thresholds not exposed as sdkconfig macros
[RST] previous run: uptime=15449 ms heap=122048 maxalloc=110580 requests=3 mode=0 last=/status

powertest（整屏纯白 + brightness 255，60 s）：
[PWR] start: full white, brightness=255, 60 s
[PWR] t=5s  heap=124816 maxalloc=114676 uptime=21003
[PWR] t=30s heap=123840 maxalloc=114676 uptime=46003
[PWR] t=60s heap=123336 maxalloc=114676 uptime=76003
[PWR] done, no reset during 60 s
```

## 4q. 图片页布局硬约束（未选图不显示 / 视窗恒 2:1 / 不撑高页面）

```
GET /image.html = 23,259 B，含：
  #vp{position:relative;width:min(100%,90vh);aspect-ratio:2/1;max-height:45vh;overflow:hidden; display:none}
  #vp.on{display:block}
  #src{position:absolute;left:0;top:0;will-change:transform}   （不参与文档流）
  #prev{width:100%;max-width:320px;aspect-ratio:2/1}
  layoutCheck()：stage>45vh+3 / ratio 偏离 2 > 0.15 / scrollHeight > innerHeight*1.6 -> console.warn + 顶部红字
  旧拖框 #box 与手柄已删除（0 处）

视窗尺寸复算（同一公式，四种视口）：
390x844  -> 390x195 ratio 2.00 <=45vh
360x640  -> 360x180 ratio 2.00 <=45vh
1280x800 -> 720x360 ratio 2.00 <=45vh
768x1024 -> 768x384 ratio 2.00 <=45vh
```

## 4r. 亮度 AGC（白帧 @255 不再 brownout）

```
公式：Lm = mean(0.299R+0.587G+0.114B)（5/6/5 展开）；load=(Lm/255)*(user/255)
      load>budget -> eff = user*budget/load；budget 默认 0.60；eff 做 8 帧滑动平均
/status: frame_mean / eff_bright / agc_budget；串口 [PWR] mean= user= eff= budget=%

白帧 @255 ×100  ：100/100 成功，uptime 19104 → 46091 单调，eff=153，frame_mean=255，无重启
黑帧 @255 ×10   ：全成功，eff 收敛到 255
亮照片 @255 ×10 ：frame_mean=200 → eff=195（255*0.6/(200/255)=195.1）
文字帧 ×10      ：frame_mean=9 → eff 回到 255
```

## 4s. #stage 命名 / hidden / build 标记

```
GET /image.html = 23,522 B
  <div id="stage" hidden>           选图后 stage.hidden=false + classList.add('on')
  #stage{position:relative;width:min(100%,90vh);aspect-ratio:2/1;max-height:45vh;overflow:hidden;touch-action:none}
  id="box" 出现 0 次（旧拖框与手柄已删）
  页面内 build 标记：build p25-Nov 29 2026-20:45:01
```

## 4t. /pageinfo（证明客户端拿的是当前页面）

```
$ curl -s http://192.168.99.38/pageinfo
{"build":"p25-Nov 29 2026-20:47:57","bytes":23522,"fnv":"0xC3CC3042","has_stage":true,"has_box":false}
$ curl -s -o NUL -w "%{size_download}" http://192.168.99.38/image.html
23522
```
旧页（有 #box 手柄、无 #stage）会给出不同的 bytes/fnv 且 has_box=true。

## 4u. 裁剪恒为 2:1（与视窗 CSS 无关）

```
function computeCrop(){
  const {w,h}=stageSize(), s=coverScale()*view.zoom;
  const cw=w/s, ch=cw/2;          // ch derived from cw: ratio is 2.000 by construction
  ...
}
```
`#stage{box-sizing:border-box;…}` —— 边框不再进入测量框。
实测：w=370 s=0.6167 -> crop 599.97×299.98（2.000）；w=366 -> 593.48×296.74（2.000）；w=320 s=0.5 -> 640×320（2.000）。
旧行为（从视窗比例推 h）：370×187 -> 1.978 -> 面板上约 1% 纵向拉伸。

## 4v. /status 带 build；60 帧 AGC 验收

```
$ curl -s http://192.168.99.38/status | jq -c '{build,frame_mean,eff_bright,agc_budget,bright,uptime_ms}'
{"build":"p25-Nov 29 2026-20:51:23","frame_mean":255,"eff_bright":153,"agc_budget":60,"bright":255,"uptime_ms":7963}

60 × 纯白整帧(16384 B) @ bright=255  ->  60/60 200，uptime 13670→31957 单调，无重启
随后 8 × 纯黑                         ->  frame_mean=0，eff_bright=255
```

## 4w. 一屏布局（无头 Chrome 实测）

```
视口       文字页溢出  图片页溢出  律动页溢出  主按钮 top  视口/3
390x844      0          0          0          38        281
360x640      0          0          0          53        213
320x568      0          0          0          38        189

图片页（390x844 / 360x640，600x1200 与 4000x1000 两张图）：
  stage 378x189 (2.000) / 348x174 (2.000)，高度 22.4% / 27.2% vh，溢出 0
  裁剪 600x300、2000x1000（均精确 2:1）；发送 → 已上屏 ok 16384

按钮 → 请求（真实设备，POST 计数各 1）：
  /text → 已发送 size=1 cols=8；展开高级改 2x → size=2 cols=4
  /notify → 已入队 queued:true
  /marquee → 滚动已开始 speed_px=3；/stop → mode idle；/idle → ok idle_len=10；/clear → 已清屏
```

## 4x. 亮度上限 / 临时提升 / 电流估算

```
/status 默认           cap=128 boost_left_s=0 bright=60 frame_mean eff_bright est_mA i_full_mA=7000
POST /bright?n=128   200  "bright=128 cap=128"
POST /bright?n=200   400  "bright exceeds cap 128, use /boost"
POST /boost {seconds:60,cap:255}  200 {"ok":true,"cap":255,"revert_in_s":60}
  之后 /status        cap=255 boost_left_s=60
POST /bright?n=200   200  "bright=200 cap=255"
POST /boost {cancel:true}         200 {"ok":true,"cap":128,"revert_in_s":0} → bright 自动回 128
POST /boost {seconds:3} + bright 220  → 3 s 后 cap=128 boost_left_s=0 bright=128（到期自动回落）
串口 cap 160 / ical 5500 → reboot → /status cap=160 i_full_mA=5500（NVS 保持）
串口 pwr 100 + boost + bright 255 + 白帧 → "[PWR] bright=255 cap=255 mean=255 eff=255 est=7000mA"
                                          /status est_mA=7000
纯黑帧 → est_mA=0；文字帧（bright=128）→ frame_mean=4 eff=239 est=80mA
页面：滑条 max=cap；超 cap 显示「亮度 200 被拒绝：bright exceeds cap 128, use /boost（点「临时提升」）」；
     「临时提升 60s」→ 按钮变「提升中 58s」、滑条 max 变 255、到期自动复原且 bright 压回 cap
```

## 4y. eff_bright 口径（绝对值、且永远 ≤ bright）

```
bright 128 + 白帧×10   -> bright=128 eff_bright=128 frame_mean=255 est_mA=3513   (7000*128/255=3514)
boost + bright 255 +
            白帧×10    -> bright=255 cap=255 eff_bright=153 est_mA=4200           (AGC 60% 压到 153)
bright 40（同帧）       -> bright=40  eff_bright=40  est_mA=1098                  (降亮度立即生效，不滞后)
idle 画面（无上传）      -> frame_mean=4 eff_bright=60 est_mA=25
```
修复点：`applyBrightness()` 改亮度时清空 8 帧窗口；`agcApply()` 把平滑值 clamp 到 `user`；
`drawIdle()` 现在也 `frameBegin/frameEnd` 计入均值。

## 4z. 边框不参与盒模型 + 裁剪整数 2:1

```css
#stage{box-sizing:border-box;box-shadow:inset 0 0 0 2px #2d7ef7;...}   /* border:0，2px 边框画在盒内 */
```
```js
const cw=Math.max(2, 2*Math.round((w/s)/2)), ch=cw/2;   // 整数、偶数宽，h 恰好是 w 的一半
```
实测（`getBoundingClientRect()` 与 `getComputedStyle` 同时取）：
```
390x844 / 600x1200   stage 378x189 ratio 2.0000  border=0px  crop 600x300   ratio 2.0000  pageH 844/844 over 0
390x844 / 4000x1000  stage 378x189 ratio 2.0000  border=0px  crop 2000x1000 ratio 2.0000  pageH 844/844 over 0
360x640 / 600x1200   stage 348x174 ratio 2.0000  border=0px  crop 600x300   ratio 2.0000  pageH 640/640 over 0
360x640 / 4000x1000  stage 348x174 ratio 2.0000  border=0px  crop 2000x1000 ratio 2.0000  pageH 640/640 over 0
```


```js
const cw=Math.max(2, 2*Math.round((w/s)/2)), ch=cw/2;   // 整数、偶数宽，h 恰好是 w 的一半
```
实测（无头 Chrome，两个视口 × 两张图）：
```
390x844 600x1200  -> stage 378x189 (2.000)  crop 600x300   (2.000)  pageH 844/844  over 0
390x844 4000x1000 -> stage 378x189 (2.000)  crop 2000x1000 (2.000)  pageH 844/844  over 0
360x640 600x1200  -> stage 348x174 (2.000)  crop 600x300   (2.000)  pageH 640/640  over 0
360x640 4000x1000 -> stage 348x174 (2.000)  crop 2000x1000 (2.000)  pageH 640/640  over 0
```

## 4aa. 合同骨架（header#top / main#body / #acts）+ 四个数

```
视口       页面   阶段       scrollH/innerH  #body scroll/client  发送按钮top  stage    ratio
360x640   文字     —          640/640          496/496              37          —        —
360x640   图片   600x1200     640/640          496/496              37       344x172   2.000
360x640   图片   4000x1000    640/640          496/496              37       344x172   2.000
360x640   律动     —          640/640          562/562              —           —        —
390x844   文字     —          844/844          700/700              37          —        —
390x844   图片   600x1200     844/844          686/686              37       374x187   2.000
390x844   图片   4000x1000    844/844          686/686              37       374x187   2.000
390x844   律动     —          844/844          766/766              —           —        —

折叠面板内控件仍生效（360x640 实测）：
  字号 3x + 发送文本      -> 已发送 size=3 cols=2 lines=1
  idle 文本 + 设置 idle   -> idle 已更新 {"ok":true,"idle_len":21}
  面板展开时 #body 内部滚 178px，documentElement 溢出仍 0
```

## 4ab. 音乐律动 /bars（**已移除 2026-11-30**）

> 本节的接口、渲染器与网页都已在 2026-11-30 按 owner 决定整体删除：`POST /bars` 不再存在，
> `/music.html` 改为 302 → `/`，`/status` 不再有 `bars_ms`/`bars_mode`。以下数据留作历史记录。

```
递增/递减/随机 三组，各连发 20 次 -> 每组 frame_hash 只有 1 个值（稳定）
三组之间 hash 互不相同，换 mode（bars/wave/dots）或换 hue 也各不相同
POST /bars -> {"ok":true,"mode":"bars","ms":0}   200
/status    -> mode=bars, bars_mode=bars|wave|dots, bars_ms=167..209, frame_mean 91/11/10, est_mA 587/71/64

断流时间线（一次上报后不再发）：
  t+0.2s mode=bars bars_ms=164   → t+3.2s mode=bars bars_ms=3163 → t+3.7s mode=idle bars_ms=0
  1.5 s 后画面冻结（增量重绘停止），3 s 后回 idle

渲染成本（串口）：[BARS] frames=50 avg=29.6ms draw=1.7ms flip=22.1ms skipped=0 mode=bars
HTTP（无上报时）：/status TTFB 0.17 s（WiFi.setSleep(false) 在 begin() 之后再调一次修掉的）
页面：360x640 与 390x844 均 docH==innerHeight、bodyOver=0、按钮 top=37
```

## 5. 当前限制（已知，未修）

- `/text` 的 `size` 字段被忽略（只有 16 px 一档）；JSON 不支持 `\uXXXX`。
- 自动换行只保证"不拆字、不越界"，不做避头尾/标点挤压；超长文本用 `scroll` 横向滚动，无纵向分页。
- `/image` 支持 raw 与 multipart 两种；非 16384 字节一律 400 且返回实际字节数。
- 低亮度 + 纯蓝单通道时 x=1、y≈32 有轻微掉档（与内容层无关，旧遗留）。
