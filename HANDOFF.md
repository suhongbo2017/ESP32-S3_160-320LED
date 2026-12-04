# P2.5 128×64 全彩模组屏 · 交接文档

> 最后更新：2026-11-30 · 固件 build `p25-Nov 30 2026-21:29:33`

## 1. 项目是什么

用一块 **ESP32-S3 N16R8** 驱动一块 **P2.5 全彩 LED 模组屏（128×64 像素，1/32 扫描，HUB12 接口）**，提供：

- 中文文字显示（GBK 全覆盖、三档字号、横向滚动、多行排版、通知队列、待机画面）
- 图片显示（1:1 原图 / 四种像素化风格 / 网页端可视裁剪）
- 手机与电脑的网页控制界面（一屏布局，HTTPS 可选）
- 亮度上限、临时提权、AGC 自动限流、电流估算（防止白屏峰值把设备拽复位）

音乐律动（`/bars`）曾实现过，**已按 owner 要求移除**，相关代码与页面已删干净。

## 2. 硬件

| 项 | 值 |
|---|---|
| 主控 | ESP32-S3-N16R8（16 MB flash / 8 MB octal PSRAM） |
| 面板 | P2.5-12864（128×64 px，1/32 扫描，HUB12 2×8 IDC） |
| 串口 | CH340 USB 串口，**固定在 COM4**（COM3 是另一块板，禁止烧录） |
| 供电 | 面板 5V 独立电源（PC 电源 5V/18A 转出）；ESP32 由电脑 USB 供电，两者共地 |

接线（面板座子 ↔ ESP32）：

```
R1=GPIO4    G1=GPIO5    B1=GPIO6    GND
R2=GPIO7    G2=GPIO15   B2=GPIO16   E=GPIO11
A=GPIO18    B=GPIO8     C=GPIO17    D=GPIO10
CLK=GPIO14  LAT=GPIO12  OE=GPIO13   GND
```

- **E 必须接**（1/32 扫描），不接只亮一半行。
- 全部引脚避开 flash(26–37)、USB(19/20)、strapping(0/3/45/46)。
- 面板输入端建议并 1000 µF + 0.1 µF；ESP32 与面板 GND 用粗线单点会合（白屏峰值电流大，细地线会把 ESP32 拽复位，见 §9）。

## 3. 目录结构

```
src/main.cpp        固件主体（显示、字库、HTTP/HTTPS、接口、页面内嵌 HTML）
src/ascii5x8.h      ASCII 5×7 字模（自绘，带裁剪，不用 Adafruit GFX 的 write()）
src/gbk_table.h     unicode → GBK 映射表（21791 对）
src/gbk_table.h*    由 tools/gen_font.py 生成
font.bin            GBK 16×16 点阵字库，770,112 B（126 lead × 190 trail × 32 B）
partitions.csv      16 MB 分区表（font 数据分区 @0x610000, 0xC0000）
platformio.ini      PlatformIO 工程（board=esp32-s3-devkitc-1, upload_port=COM4）
certs/              自签证书（cert.pem 公开、key.pem/cert.h 私钥，见 §8）
tools/              字库生成、图片转换、推送脚本、证书生成、压测、串口抓取
docs/ACCEPTANCE.md  各阶段验收原始数据
bench/              解码可行性验证工程（JPEGDEC/lodepng/AnimatedGIF，独立于主固件）
```

## 4. 构建与烧录

```bash
# 首次：生成证书（仓库不含私钥）
bash tools/gen_cert.sh 192.168.99.38 p25.local

# 编译烧录
cd H:/PI/P25_Panel_Test
pio run -t upload            # platformio.ini 里已是 COM4

# 单独烧字库（只需在改字库时）
python -m esptool --chip esp32s3 --port COM4 --baud 921600 write_flash 0x610000 font.bin
```

- 烧录后串口 115200 可看到 `[PIN]`、`[CFG]`、`[FONT] partition ok`、`[RST]` 等诊断行。
- 改字库：`python tools/gen_font.py`（从 `C:\Windows\Fonts\simsun.ttc` 生成 font.bin 与 gbk_table.h），再烧字库分区。

## 5. 显示参数（已冻结，勿随意改）

`128×64 / 1-32 扫描 / SHIFTREG / 10 MHz / clkphase=1 / depth=8 / latch_blanking=8 / 双缓冲 / refresh ≥ 60 Hz`

- **latch_blanking=8 是关键**：库默认 4，行首尾 OE 消隐窗口不足，最外一列会锁到上一 bitplane 的数据，表现为边缘蓝闪。
- `clkphase` 必须为 1。
- 面板 128 行需要 6 位地址，本库只有 A–E（32 地址 × 2 行 = 64 行上限），所以**不能驱动 128 行高的屏**。

## 6. 接口一览（HTTP 与 HTTPS 同源）

```
GET  /status              运行状态 JSON（mode/ip/heap/frame_mean/eff_bright/est_mA/loop_busy_ms/marq_x…）
GET  /api                 能力与 build 清单（has_cap/has_agc/https/cert_san/routes…）
GET  /pageinfo            页面 build 与字节数
GET  /frame               当前帧原样：128×64 RGB565 小端 16,384 B（像素级自测用）
GET  /                    文字页 / GET /image.html 图片页（/music.html 302→/）
POST /text                {"text","color","align","x","y","size":1..3,"line","max_lines","scroll","speed","loop"}
POST /notify              {"text","color","align","hold_ms","bg"} → 进队列（容量 8，满丢最旧）
POST /marquee             {"text","color","speed_ms":20..300,"loop"}（兼容 speed_px 1..8）
POST /stop | /clear       停止 / 清屏
POST /idle                {"text","color"} 待机画面
POST /image               body=16384 B RGB565（1:1 原图）
POST /pixel?size=128x64&style=photo|pixel|mono|duo&blocks&levels&dither&bright&contrast&invert&fg&bg
POST /bright?n=0..255     受 cap 限制；超 cap 返回 400
POST /boost               {"seconds":60,"cap":255} 临时提权，到期自动回落；{"cancel":true} 立即回落
POST /netip               {"ip":"192.168.99.38"} 设静态 IP 并重启；{"mode":"dhcp"} 清除
```

- 错误统一 400 + 中文说明（如「通知内容不能为空」）；请求体上限 18 KB（/pixel 为 64 KB 级缓冲）。
- 传输层：自写最小 HTTP/1.1（非阻塞 parked socket、keep-alive、gzip 无）；HTTPS 用 mbedTLS + 自签 EC 证书。

## 7. 功耗与亮度

- **默认亮度上限 `cap=128`（50%）**，存 NVS；`/bright` 超过 cap 返回 400，必须用 `/boost` 临时提权（默认 60 s，到期回落）。
- **AGC**：按帧平均亮度 `frame_mean` 计算负载 `(mean/255)×(eff/255)`，超过预算（默认 60%）就等比压低 `eff`；纯白 @255 会被压到 `eff≈153`。
- **电流估算**：`est_mA = i_full_mA × frame_mean/255 × eff_bright/255`，`i_full_mA` 默认 7000（可用 `ical <mA>` 校准）。

| 画面 | 亮度 50% | 亮度 100% |
|---|---|---|
| 全黑 | ≈0 A | ≈0 A |
| 纯文字 | ≈0.4 A | ≈0.8 A |
| 一般照片（mean≈110） | ≈1.5 A | ≈3.0 A |
| 纯白整屏 | ≈3.5 A | ≈7.0 A |

线性模型，BCM 低位占空比带来非线性，实测偏差约 ±20%；串电流表后用 `ical` 校准可消除。

## 8. 网络、证书与安全上下文

- 静态 IP：**192.168.99.38/24，网关 192.168.99.1**（`/netip` 设置，NVS 持久化）。
- mDNS：**`p25.local`**（iOS 可直接用；部分 Android 解析不稳，仍建议用 IP）。
- 自签证书 SAN：`IP:192.168.99.38, IP:192.168.99.8, DNS:p25.local`。**换 IP 必须重签**：`bash tools/gen_cert.sh <新IP> [dns...]` 再编译烧录。
- 私钥策略：仓库**不提交** `certs/key.pem` 与 `certs/cert.h`（含私钥），首次构建前必须跑 `gen_cert.sh`。
- 需要 `getUserMedia`（浏览器麦克风）等安全上下文能力时，必须走 `https://`；首次访问浏览器需点「继续访问」。

## 9. 已知限制（不修，写清即可）

1. **HTTPS 整页下发时 loop 被占 1–1.5 s**（28 KB 页面分块写 + TLS 记录）；HTTP 不受影响。
2. `tls_failures` 会统计 Chrome 提前掐断的投机握手（串口为 SSL EOF），不是服务端故障。
3. HTTP 单连接一次请求（无 keep-alive 复用），高频推送请用 HTTPS 或降低频率。
4. 每请求固定开销已优化到 median ~100 ms / p95 ~150 ms（同网段）；跨境/跨 VLAN 会更高。
5. 面板边缘 1px 亮度一致性受 latch=8 限制，已最优；进一步需硬件级 MOS 管/电容。
6. 供电未做硬件加固前，**不要长时间保持 `boost` 到 255 + 纯白画面**（AGC 会压，但仍有风险）。

## 10. 故障排查

| 现象 | 排查 |
|---|---|
| 屏不亮 | 5V 是否到面板、E 脚是否接、`[CFG]` 是否 1/32 scan |
| 边缘一列闪/蓝边 | `latch_blanking` 是否 8、`clkphase` 是否 1 |
| 中文乱码 | 字库是否烧到 0x610000、`gbk_table.h` 与 font.bin 是否同一次生成 |
| 白屏/亮图时重启 | 供电跌落：查 `/api` 的 `reset_reason`（brownout）与串口 `[RST] previous run` |
| 网页打不开 | 是否 https（证书 SAN 是否含当前 IP）、`no-store` 是否生效 |
| 请求很慢 | 看 `/status` 的 `loop_busy_ms`/`max_block_ms`，以及是否有空闲 TLS 连接占槽 |
| 文字/英文位置怪 | 字号、ASCII 基线（`y+9*sc`，贴底对齐）、字符是否缺字（`missing` 字段） |

## 11. 验收数据摘要（历史）

- 连续 `/image` 上传：200 张 @100 ms 全部成功、uptime 单调（早前版本有过堆碎片崩溃，已改为固定缓冲 + 零分配热路径）。
- 纯白 @255：AGC 生效时 100 张无重启，`eff=153`。
- 中文：GBK 21,791 字；随机 273 字与 simsun 渲染逐像素一致。
- 滚动速度：40/160/240 ms/px → 24.98 / 6.19 / 4.21 px/s（±1–2%）。
- 布局：390×844、360×640、1560×900 三视口页面溢出 0，图片页舞台恒 2:1。

## 12. 后续可做

- 硬件加固（粗地线、1000 µF、ESP32 同源供电）后解锁 255 真实亮度。
- 行级翻页 / 多页轮播；emoji 位图；PNG 直传（需解码器）。
- keep-alive 的 HTTP 侧扩展、多客户端并发压测。

> 只对 COM4 烧录；COM3 是另一块板（AP 模式），不要用它。
