#include <string.h>
#include "cam_preproc.h"

const char *cam_preproc_name(cam_preproc_mode_t m)
{
    return (m == CAM_PREPROC_TOPCUT_NORM) ? "topcut_norm" : "baseline";
}

bool cam_preproc_parse(const char *s, cam_preproc_mode_t *out)
{
    if (!s || !out) return false;
    if (strcmp(s, "baseline") == 0) {
        *out = CAM_PREPROC_BASELINE;
        return true;
    }
    if (strcmp(s, "topcut_norm") == 0) {
        *out = CAM_PREPROC_TOPCUT_NORM;
        return true;
    }
    return false;
}

static inline uint8_t stretch_px(uint8_t p, uint8_t min_v, uint32_t span)
{
    if (span == 0) return p;
    uint32_t num = (uint32_t)(p - min_v) * 255u;
    uint32_t v = num / span;
    return (v > 255u) ? 255u : (uint8_t)v;
}

void cam_preproc_gray160x120_to_packed64(const uint8_t *raw,
                                         cam_preproc_mode_t mode,
                                         uint8_t packed_out[CAM_PACKED64_LEN])
{
    int y0 = 0;
    uint8_t min_v = 0;
    uint32_t span = 0;

    if (mode == CAM_PREPROC_TOPCUT_NORM) {
        y0 = (CAM_RAW_H * 35 + 50) / 100; /* 42: cut top 35% ceiling glare */
        uint8_t lo = 255, hi = 0;
        for (int y = y0; y < CAM_RAW_H; y++) {
            const uint8_t *row = &raw[y * CAM_RAW_W];
            for (int x = 0; x < CAM_RAW_W; x++) {
                uint8_t v = row[x];
                if (v < lo) lo = v;
                if (v > hi) hi = v;
            }
        }
        min_v = lo;
        span = (uint32_t)(hi - lo);
    }

    int src_h = CAM_RAW_H - y0;
    memset(packed_out, 0, CAM_PACKED64_LEN);

    for (int dy = 0; dy < CAM_OUT_H; dy++) {
        uint32_t sy_q8 = (uint32_t)dy * (uint32_t)(src_h - 1) * 256u / (uint32_t)(CAM_OUT_H - 1);
        int sy0 = y0 + (int)(sy_q8 >> 8);
        int sy1 = (sy0 + 1 < CAM_RAW_H) ? (sy0 + 1) : sy0;
        uint32_t fy = sy_q8 & 0xFFu;
        uint32_t iy = 256u - fy;

        for (int dx = 0; dx < CAM_OUT_W; dx++) {
            uint32_t sx_q8 = (uint32_t)dx * (uint32_t)(CAM_RAW_W - 1) * 256u / (uint32_t)(CAM_OUT_W - 1);
            int sx0 = (int)(sx_q8 >> 8);
            int sx1 = (sx0 + 1 < CAM_RAW_W) ? (sx0 + 1) : sx0;
            uint32_t fx = sx_q8 & 0xFFu;
            uint32_t ix = 256u - fx;

            uint8_t p00 = raw[sy0 * CAM_RAW_W + sx0];
            uint8_t p01 = raw[sy0 * CAM_RAW_W + sx1];
            uint8_t p10 = raw[sy1 * CAM_RAW_W + sx0];
            uint8_t p11 = raw[sy1 * CAM_RAW_W + sx1];
            if (mode == CAM_PREPROC_TOPCUT_NORM && span > 0) {
                p00 = stretch_px(p00, min_v, span);
                p01 = stretch_px(p01, min_v, span);
                p10 = stretch_px(p10, min_v, span);
                p11 = stretch_px(p11, min_v, span);
            }

            uint32_t top = p00 * ix + p01 * fx;
            uint32_t bot = p10 * ix + p11 * fx;
            uint32_t val = (top * iy + bot * fy + 32768u) >> 16;
            if (val > 255u) val = 255u;
            uint8_t q4 = (uint8_t)(val >> 4);

            unsigned idx = (unsigned)(dy * CAM_OUT_W + dx);
            if ((idx & 1u) == 0u) {
                packed_out[idx >> 1] = q4;
            } else {
                packed_out[idx >> 1] |= (uint8_t)(q4 << 4);
            }
        }
    }
}

#ifndef CAM_PREPROC_HOST_TEST
#include "esp_camera.h"

esp_err_t cam_hw_init(void)
{
    /* AI-Thinker ESP32-CAM pinout; keeps GPIO16 (PSRAM) and GPIO4 (flash LED) untouched. */
    camera_config_t cfg = {
        .pin_pwdn = 32,
        .pin_reset = -1,
        .pin_xclk = 0,
        .pin_sccb_sda = 26,
        .pin_sccb_scl = 27,
        .pin_d7 = 35,
        .pin_d6 = 34,
        .pin_d5 = 39,
        .pin_d4 = 36,
        .pin_d3 = 21,
        .pin_d2 = 19,
        .pin_d1 = 18,
        .pin_d0 = 5,
        .pin_vsync = 25,
        .pin_href = 23,
        .pin_pclk = 22,
        .xclk_freq_hz = 20000000,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,
        .pixel_format = PIXFORMAT_GRAYSCALE,
        .frame_size = FRAMESIZE_QQVGA,
        .jpeg_quality = 12,
        .fb_count = 1,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_LATEST,
    };
    return esp_camera_init(&cfg);
}

void cam_hw_deinit(void)
{
    esp_camera_deinit();
}

bool cam_hw_capture_raw(uint8_t raw_out[CAM_RAW_LEN])
{
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) return false;
    bool ok = (fb->len == CAM_RAW_LEN);
    if (ok) memcpy(raw_out, fb->buf, CAM_RAW_LEN);
    esp_camera_fb_return(fb);
    return ok;
}
#endif
