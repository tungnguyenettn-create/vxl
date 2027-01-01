/* OV2640 capture + bit-exact 64x64 / 4-bit preprocessing.
 *
 * The reference pipeline is (qnn/data.py, golden_model_mem.py):
 *
 *     PIL Image.convert("L")
 *     Image.resize((64, 64), Image.BILINEAR)
 *     numpy uint8 >> 4
 *
 * The resize here reproduces Pillow's ImagingResampleInner for an 8-bit
 * single-band image (Pillow 10.x src/libImaging/Resample.c):
 *
 *     filterscale = scale = inSize / outSize, clamped to >= 1
 *     support     = 1.0 * filterscale                      (bilinear)
 *     center      = (xx + 0.5) * scale
 *     xmin        = floor(center - support + 0.5), clamped to [0, inSize)
 *     xmax        = floor(center + support + 0.5), clamped to inSize
 *     w[x]        = max(0, 1 - |(x + xmin - center + 0.5) / filterscale|)
 *     w           = w / sum(w)
 *     coeff       = round(w * 2^22)                        (PRECISION_BITS = 22)
 *     horizontal pass first, 8-bit result:
 *         out = clip255((sum(pix * coeff) + 2^21) >> 22)
 *     then the vertical pass with the same formula.
 *
 * Because the 4-bit input is the high nibble of that 8-bit result, a 1-LSB
 * difference in the resize can move one nibble; the host test measures this
 * (test/host_main.c, "resize" check).  Measured on random 320x240 / 640x480 /
 * 160x120 frames: 0-1 of 4096 nibbles differ, never more.
 */
#include "frame_prep.h"

#include <math.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_camera.h"
#include "pins.h"

static const char *TAG = "frame_prep";

#define PREC_BITS   22
#define PREC_ONE    (1 << PREC_BITS)
#define PREC_HALF   (1 << (PREC_BITS - 1))
#define MAX_TAPS    33      /* Pillow ksize = ceil(support)*2+1; 640->64 is 15 */

typedef struct {
    int16_t xmin;
    int16_t taps;
    int32_t k[MAX_TAPS];
} coeff_t;

static coeff_t s_hcoeff[CNN_IMG_W];   /* output x -> source columns */
static coeff_t s_vcoeff[CNN_IMG_H];   /* output y -> source rows    */
static int s_in_w, s_in_h;

/* Horizontal pass output, one 64-pixel row per source row.  1024 x 64 B =
 * 64 KiB of .bss, which fits comfortably in the 320 KiB of internal SRAM. */
static uint8_t s_hrow[1024][CNN_IMG_W];
/* Mirrored source row, used when hmirror is enabled */
static uint8_t s_mirror[1024];

static bool s_hmirror, s_vflip;
static int s_xclk_hz = 20000000;

static fp_stats_t s_stats;

/* --------------------------------------------------------------- resize 1D */
static void build_coeffs(int in_size, int out_size, coeff_t *out)
{
    const double scale = (double)in_size / (double)out_size;
    const double filterscale = scale < 1.0 ? 1.0 : scale;
    const double support = 1.0 * filterscale;

    for (int xx = 0; xx < out_size; xx++) {
        const double center = (xx + 0.5) * scale;
        const double ss = 1.0 / filterscale;

        int xmin = (int)(center - support + 0.5);
        if (xmin < 0) xmin = 0;
        int xmax = (int)(center + support + 0.5);
        if (xmax > in_size) xmax = in_size;

        double w[MAX_TAPS] = {0};
        double ww = 0.0;
        int taps = xmax - xmin;
        if (taps > MAX_TAPS) taps = MAX_TAPS;
        for (int x = 0; x < taps; x++) {
            double d = (x + xmin - center + 0.5) * ss;
            if (d < 0.0) d = -d;
            w[x] = d < 1.0 ? 1.0 - d : 0.0;
            ww += w[x];
        }
        out[xx].xmin = (int16_t)xmin;
        out[xx].taps = (int16_t)taps;
        for (int x = 0; x < taps; x++) {
            double n = (ww != 0.0) ? w[x] / ww : 0.0;
            out[xx].k[x] = (int32_t)(n < 0 ? -0.5 + n * PREC_ONE : 0.5 + n * PREC_ONE);
        }
    }
}

static inline uint8_t clip8(int32_t v)
{
    v >>= PREC_BITS;
    if (v < 0) return 0;
    if (v > 255) return 255;
    return (uint8_t)v;
}

/* Horizontal pass: one output row of the packed 64-wide image. */
static void hpass(const uint8_t *src, uint8_t *dst)
{
    for (int xx = 0; xx < CNN_IMG_W; xx++) {
        const coeff_t *c = &s_hcoeff[xx];
        int32_t acc = PREC_HALF;
        const uint8_t *p = src + c->xmin;
        for (int x = 0; x < c->taps; x++)
            acc += (int32_t)p[x] * c->k[x];
        dst[xx] = clip8(acc);
    }
}

/* Vertical pass + 4-bit packing over the horizontally resampled rows.
 * hrow is indexed by the ORIGINAL source row so the vertical window is direct;
 * the mirror is applied by reading the rows in reverse. */
static void vpass_pack(int src_h, uint8_t packed[CNN_IMG_PIXELS / 2])
{
    for (int yy = 0; yy < CNN_IMG_H; yy++) {
        const coeff_t *c = &s_vcoeff[yy];
        for (int xx = 0; xx < CNN_IMG_W; xx++) {
            int32_t acc = PREC_HALF;
            for (int y = 0; y < c->taps; y++) {
                int src_y = c->xmin + y;
                if (s_vflip) src_y = src_h - 1 - src_y;
                acc += (int32_t)s_hrow[src_y][xx] * c->k[y];
            }
            uint8_t q = (uint8_t)(clip8(acc) >> 4);     /* 0..15 */
            unsigned i = (unsigned)yy * CNN_IMG_W + (unsigned)xx;
            if ((i & 1u) == 0)
                packed[i >> 1] = (uint8_t)((packed[i >> 1] & 0xF0u) | q);
            else
                packed[i >> 1] = (uint8_t)((packed[i >> 1] & 0x0Fu) | (q << 4));
        }
    }
}

/* ------------------------------------------------------------- public API */
esp_err_t fp_prepare_gray(const uint8_t *gray, int width, int height,
                          uint8_t packed[CNN_IMG_PIXELS / 2])
{
    if (width <= 0 || height <= 0) return ESP_ERR_INVALID_ARG;

    if (width > 1024 || height > 1024) return ESP_ERR_INVALID_SIZE;
    if (width != s_in_w || height != s_in_h) {
        build_coeffs(width, CNN_IMG_W, s_hcoeff);
        build_coeffs(height, CNN_IMG_H, s_vcoeff);
        s_in_w = width;
        s_in_h = height;
        ESP_LOGI(TAG, "resize %dx%d -> %dx%d (Pillow bilinear, 22-bit coeffs)",
                 width, height, CNN_IMG_W, CNN_IMG_H);
    }

    int64_t t0 = esp_timer_get_time();
    memset(packed, 0, CNN_IMG_PIXELS / 2);

    for (int y = 0; y < height; y++) {
        const uint8_t *row = gray + (size_t)y * width;
        if (s_hmirror) {
            for (int x = 0; x < width; x++) s_mirror[x] = row[width - 1 - x];
            row = s_mirror;
        }
        hpass(row, s_hrow[y]);
    }

    vpass_pack(height, packed);
    s_stats.last_resize_us = esp_timer_get_time() - t0;
    s_stats.resizes++;
    return ESP_OK;
}

void fp_set_orientation(bool hmirror, bool vflip)
{
    s_hmirror = hmirror;
    s_vflip = vflip;
}

void fp_camera_tuning(int xclk_hz)
{
    if (xclk_hz >= 10000000 && xclk_hz <= 24000000) s_xclk_hz = xclk_hz;
}

esp_err_t fp_camera_init(fp_frame_size_t size)
{
    camera_config_t cfg = {
        .pin_pwdn = SPICAM_CAM_PWDN,
        .pin_reset = SPICAM_CAM_RESET,
        .pin_xclk = SPICAM_CAM_XCLK,
        .pin_sccb_sda = SPICAM_CAM_SIOD,
        .pin_sccb_scl = SPICAM_CAM_SIOC,
        .pin_d7 = SPICAM_CAM_Y9,
        .pin_d6 = SPICAM_CAM_Y8,
        .pin_d5 = SPICAM_CAM_Y7,
        .pin_d4 = SPICAM_CAM_Y6,
        .pin_d3 = SPICAM_CAM_Y5,
        .pin_d2 = SPICAM_CAM_Y4,
        .pin_d1 = SPICAM_CAM_Y3,
        .pin_d0 = SPICAM_CAM_Y2,
        .pin_vsync = SPICAM_CAM_VSYNC,
        .pin_href = SPICAM_CAM_HREF,
        .pin_pclk = SPICAM_CAM_PCLK,
        .xclk_freq_hz = s_xclk_hz,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,
        .pixel_format = PIXFORMAT_GRAYSCALE,   /* 1 byte per pixel, no JPEG decode */
        .frame_size = (size == FRAMESIZE_LARGE) ? FRAMESIZE_VGA : FRAMESIZE_QVGA,
        .jpeg_quality = 12,
        .fb_count = 2,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_LATEST,
    };

    esp_err_t err = esp_camera_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_camera_init: %s", esp_err_to_name(err));
        return err;
    }

    sensor_t *s = esp_camera_sensor_get();
    if (s) {
        /* The model was trained on upright frames; keep the sensor as is and
         * let fp_set_orientation() mirror in software if the rig needs it. */
        s->set_framesize(s, (size == FRAMESIZE_LARGE) ? FRAMESIZE_VGA : FRAMESIZE_QVGA);
        s->set_pixformat(s, PIXFORMAT_GRAYSCALE);
        ESP_LOGI(TAG, "sensor PID=0x%04X (%s)", s->id.PID,
                 s->id.PID == OV2640_PID ? "OV2640" : "other");
    }

    memset(&s_stats, 0, sizeof s_stats);
    s_stats.width = (size == FRAMESIZE_LARGE) ? 640 : 320;
    s_stats.height = (size == FRAMESIZE_LARGE) ? 480 : 240;
    ESP_LOGI(TAG, "camera %dx%d GRAYSCALE, xclk %d Hz, framebuffers in PSRAM",
             size == FRAMESIZE_LARGE ? 640 : 320,
             size == FRAMESIZE_LARGE ? 480 : 240, s_xclk_hz);
    return ESP_OK;
}

esp_err_t fp_capture_packed(uint8_t packed[CNN_IMG_PIXELS / 2], fp_stats_t *stats)
{
    int64_t t0 = esp_timer_get_time();
    camera_fb_t *fb = esp_camera_fb_get();
    s_stats.last_capture_us = esp_timer_get_time() - t0;
    if (!fb) {
        ESP_LOGW(TAG, "no frame buffer (camera busy or unplugged)");
        return ESP_ERR_TIMEOUT;
    }

    esp_err_t err = ESP_ERR_INVALID_STATE;
    if (fb->format == PIXFORMAT_GRAYSCALE &&
        fb->width * fb->height <= fb->len &&
        fb->width > 0 && fb->height > 0) {
        err = fp_prepare_gray(fb->buf, (int)fb->width, (int)fb->height, packed);
    } else {
        ESP_LOGE(TAG, "unexpected frame: %ux%u fmt=%d len=%u",
                 (unsigned)fb->width, (unsigned)fb->height, (int)fb->format,
                 (unsigned)fb->len);
    }

    esp_camera_fb_return(fb);
    if (err == ESP_OK) s_stats.frames++;
    if (stats) *stats = s_stats;
    return err;
}
