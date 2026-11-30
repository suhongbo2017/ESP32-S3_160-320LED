/* Decode feasibility bench for ESP32-S3 (standalone; not part of the panel firmware).
 * Measures, for each stack: decode time, peak heap/PSRAM use, and (GIF) frame rate. */
#include <Arduino.h>
#include <esp_heap_caps.h>
#include <TJpg_Decoder.h>
#include <AnimatedGIF.h>
#include <lodepng.h>
#include <JPEGDEC.h>
#include "assets.h"

static uint16_t *jpgBuf = nullptr;   // 320x240 RGB565 = 153600 B
static uint8_t  *pngBuf = nullptr;   // decoded RGBA
static uint16_t *gifBuf = nullptr;   // 160x160 RGB565 = 51200 B
static uint32_t gifFrames = 0;
static TJpg_Decoder tjpg;      /* large workspace: keep it out of the 8 KB loop stack */
static JPEGDEC jdec;

static void heapReport(const char *tag) {
  Serial.printf("[HEAP] %-10s free8=%u largest8=%u psram=%u\n", tag,
                (unsigned)heap_caps_get_free_size(MALLOC_CAP_8BIT),
                (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_8BIT),
                (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
}

static bool jpgCb(int16_t x, int16_t y, uint16_t w, uint16_t h, uint16_t *bitmap) {
  if (!jpgBuf) return false;
  for (uint16_t j = 0; j < h; j++)
    for (uint16_t i = 0; i < w; i++) {
      const int px = x + i, py = y + j;
      if (px >= 0 && px < 320 && py >= 0 && py < 240) jpgBuf[py * 320 + px] = bitmap[j * w + i];
    }
  return true;
}

static void gifDraw(GIFDRAW *d) {
  if (!gifBuf || !d->pPixels || !d->pPalette) return;
  /* callback arrives one source line at a time; expand through the palette */
  for (int x = 0; x < d->iWidth; x++) {
    const int px = d->iX + x, py = d->iY + d->y;
    if (px < 0 || px >= 160 || py < 0 || py >= 160) continue;
    const uint8_t idx = d->pPixels[x];
    if (d->ucHasTransparency && idx == d->ucTransparent) continue;
    gifBuf[py * 160 + px] = d->pPalette[idx];
  }
}

static int jpegDraw(JPEGDRAW *d) {
  if (jpgBuf)
    for (int y = 0; y < d->iHeight; y++)
      for (int x = 0; x < d->iWidth; x++) {
        const int px = d->x + x, py = d->y + y;
        if (px >= 0 && px < 320 && py >= 0 && py < 240)
          jpgBuf[py * 320 + px] = d->pPixels[y * d->iWidth + x];
      }
  return 1;
}

static void benchJpegDec() {
  jpgBuf = (uint16_t *)heap_caps_malloc(320 * 240 * 2, MALLOC_CAP_SPIRAM);
  heapReport("jpegdec:before");
  const uint32_t t0 = micros();
  uint8_t *src = (uint8_t *)heap_caps_malloc(sizeof(JPG320), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  if (!src) { Serial.println("[JPG2] no internal buffer"); return; }
  memcpy(src, JPG320, sizeof(JPG320));
  const int ok = jdec.openRAM(src, sizeof(JPG320), jpegDraw);
  int ms = -1;
  if (ok) { jdec.setPixelType(RGB565_LITTLE_ENDIAN); ms = jdec.decode(0, 0, 0); jdec.close(); }
  const uint32_t us = micros() - t0;
  Serial.printf("[JPG2] JPEGDEC 320x240 open=%d decode=%d %u us (%.1f ms) buf=%u B\n",
                ok, ms, (unsigned)us, us / 1000.0, 320 * 240 * 2);
  heapReport("jpegdec:after");
}

static void benchJpeg() {
  jpgBuf = (uint16_t *)heap_caps_malloc(320 * 240 * 2, MALLOC_CAP_SPIRAM);
  heapReport("jpg:before");
  {
    uint32_t sum = 0;
    for (uint32_t i = 0; i < sizeof(JPG320); i++) sum = (sum * 31u) + JPG320[i];
    Serial.printf("[JPG] head=%02X %02X %02X %02X size=%u sum=%08X b1000=%02X %02X %02X %02X\n",
                  JPG320[0], JPG320[1], JPG320[2], JPG320[3], (unsigned)sizeof(JPG320),
                  (unsigned)sum, JPG320[1000], JPG320[1001], JPG320[1002], JPG320[1003]);
  }
  {
    uint16_t w = 0, h = 0;
    const int pr = (int)tjpg.getJpgSize(&w, &h, JPG320, sizeof(JPG320));
    Serial.printf("[JPG] getJpgSize(flash) rc=%d %ux%u\n", pr, w, h);
    uint8_t *copy = (uint8_t *)heap_caps_malloc(sizeof(JPG320), MALLOC_CAP_SPIRAM);
    memcpy(copy, JPG320, sizeof(JPG320));
    const int pr2 = (int)tjpg.getJpgSize(&w, &h, copy, sizeof(JPG320));
    Serial.printf("[JPG] getJpgSize(psram copy) rc=%d %ux%u\n", pr2, w, h);
  }
  const uint32_t t0 = micros();
  tjpg.setCallback(jpgCb);
  const int ok = (int)tjpg.drawJpg(0, 0, JPG320, sizeof(JPG320));
  const uint32_t us = micros() - t0;
  Serial.printf("[JPG] tjpgd 320x240 ok=%d %u us (%.1f ms) buf=%u B\n", (int)ok, (unsigned)us, us / 1000.0, 320 * 240 * 2);
  heapReport("jpg:after");
}

static void benchPng() {
  heapReport("png:before");
  unsigned w = 0, h = 0;
  const uint32_t t0 = micros();
  const unsigned err = lodepng_decode32(&pngBuf, &w, &h, PNG256, sizeof(PNG256));
  const uint32_t us = micros() - t0;
  Serial.printf("[PNG] lodepng 256x256 err=%u %ux%u %u us (%.1f ms)\n", err, w, h, (unsigned)us, us / 1000.0);
  if (err) Serial.printf("[PNG] %s\n", lodepng_error_text(err));
  heapReport("png:after");
}

static void benchGif() {
  gifBuf = (uint16_t *)heap_caps_malloc(160 * 160 * 2, MALLOC_CAP_SPIRAM);
  heapReport("gif:before");
  AnimatedGIF gif;
  gif.begin(LITTLE_ENDIAN_PIXELS);
  const uint32_t t0 = micros();
  const int opened = gif.open((uint8_t *)GIF160, (int)sizeof(GIF160), gifDraw);
  Serial.printf("[GIF] open rc=%d canvas=%dx%d\n", opened, gif.getCanvasWidth(), gif.getCanvasHeight());
  if (opened == GIF_SUCCESS) {
    int d0 = 0;
    const int pf = gif.playFrame(true, &d0);
    Serial.printf("[GIF] first playFrame rc=%d delay=%d frames=%u\n", pf, d0, (unsigned)gifFrames);
  }
  if (opened != GIF_SUCCESS) { gif.close(); return; }
  int loops = 0;
  do {
    int delayMs = 0;
    if (gif.playFrame(true, &delayMs) == 0) break;
    loops++;
  } while (loops < 8);
  const uint32_t us = micros() - t0;
  gif.close();
  Serial.printf("[GIF] AnimatedGIF 160x160 frames=%u %u us (%.1f ms/frame, %.1f fps decode-bound)\n",
                (unsigned)gifFrames, (unsigned)us, us / 1000.0 / (gifFrames ? gifFrames : 1),
                gifFrames ? (gifFrames * 1000000.0 / us) : 0.0);
  heapReport("gif:after");
}

static void gifTask(void *) { benchGif(); vTaskDelete(nullptr); }

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println();
  Serial.println("=== decode feasibility bench (ESP32-S3 N16R8) ===");
  Serial.printf("chip=%s psram=%u KB\n", ESP.getChipModel(), (unsigned)(ESP.getPsramSize() / 1024));
  heapReport("boot");
  xTaskCreatePinnedToCore(gifTask, "gifbench", 32768, nullptr, 1, nullptr, 0);
  delay(3000);
  benchJpeg();
  delay(200);
  benchJpegDec();
  delay(200);
  benchPng();
  delay(200);
  Serial.println("[DONE]");
}

void loop() { delay(1000); }
