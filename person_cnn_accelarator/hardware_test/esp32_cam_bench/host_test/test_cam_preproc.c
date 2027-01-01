#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "cam_preproc.h"

static int g_fails = 0;
#define CHECK(cond, msg) do { if (!(cond)) { g_fails++; printf("FAIL: %s\n", msg); } } while (0)

static uint8_t unpack_px(const uint8_t packed[CAM_PACKED64_LEN], unsigned i)
{
    return (uint8_t)((packed[i >> 1] >> (4u * (i & 1u))) & 0xFu);
}

int main(void)
{
    static uint8_t raw[CAM_RAW_LEN];
    static uint8_t out1[CAM_PACKED64_LEN];
    static uint8_t out2[CAM_PACKED64_LEN];

    /* 1. Baseline uniform */
    memset(raw, 0xA3, sizeof raw);
    cam_preproc_gray160x120_to_packed64(raw, CAM_PREPROC_BASELINE, out1);
    int bad = 0;
    for (unsigned i = 0; i < 4096; i++) {
        if (unpack_px(out1, i) != 0xA) bad++;
    }
    CHECK(bad == 0, "baseline uniform 0xA3 -> all 0xA");

    /* 2. Baseline horizontal ramp & nibble packing */
    for (int y = 0; y < CAM_RAW_H; y++) {
        for (int x = 0; x < CAM_RAW_W; x++) {
            raw[y * CAM_RAW_W + x] = (uint8_t)((x * 255) / (CAM_RAW_W - 1));
        }
    }
    cam_preproc_gray160x120_to_packed64(raw, CAM_PREPROC_BASELINE, out1);
    CHECK(unpack_px(out1, 0) == 0, "ramp left edge is 0");
    CHECK(unpack_px(out1, 63) == 15, "ramp right edge is 15");
    CHECK((out1[0] & 0x0F) == unpack_px(out1, 0) && ((out1[0] >> 4) & 0x0F) == unpack_px(out1, 1),
          "low nibble even, high nibble odd");
    int nonmono = 0;
    for (int y = 0; y < 64; y++) {
        for (int x = 1; x < 64; x++) {
            if (unpack_px(out1, (unsigned)(y * 64 + x)) < unpack_px(out1, (unsigned)(y * 64 + x - 1))) {
                nonmono++;
            }
        }
    }
    CHECK(nonmono == 0, "ramp row monotonic non-decreasing");

    /* 3. Topcut ignores bright ceiling (rows 0..41) */
    for (int y = 0; y < CAM_RAW_H; y++) {
        for (int x = 0; x < CAM_RAW_W; x++) {
            raw[y * CAM_RAW_W + x] = (y < 42) ? 255 : (uint8_t)(20 + (y - 42) * 2);
        }
    }
    cam_preproc_gray160x120_to_packed64(raw, CAM_PREPROC_TOPCUT_NORM, out1);
    for (int y = 0; y < 42; y++) memset(&raw[y * CAM_RAW_W], 0, CAM_RAW_W);
    cam_preproc_gray160x120_to_packed64(raw, CAM_PREPROC_TOPCUT_NORM, out2);
    CHECK(memcmp(out1, out2, sizeof out1) == 0, "topcut ignores rows 0..41");
    CHECK(unpack_px(out1, 0) == 0 && unpack_px(out1, 4095) == 15, "topcut stretches gradient to 0..15");

    /* 4. Flat frames must not divide by zero */
    uint8_t flats[3] = { 0, 128, 255 };
    for (int k = 0; k < 3; k++) {
        memset(raw, flats[k], sizeof raw);
        cam_preproc_gray160x120_to_packed64(raw, CAM_PREPROC_TOPCUT_NORM, out1);
        uint8_t exp_q = (uint8_t)(flats[k] >> 4);
        int fbad = 0;
        for (unsigned i = 0; i < 4096; i++) {
            if (unpack_px(out1, i) != exp_q) fbad++;
        }
        CHECK(fbad == 0, "flat frame topcut_norm preserves value safely");
    }

    /* 5. Mode parsing */
    cam_preproc_mode_t m;
    CHECK(cam_preproc_parse("baseline", &m) && m == CAM_PREPROC_BASELINE, "parse baseline");
    CHECK(cam_preproc_parse("topcut_norm", &m) && m == CAM_PREPROC_TOPCUT_NORM, "parse topcut_norm");
    CHECK(!cam_preproc_parse("invalid", &m), "parse invalid returns false");

    if (g_fails) {
        printf("TEST_CAM_PREPROC FAIL (%d)\n", g_fails);
        return 1;
    }
    printf("TEST_CAM_PREPROC PASS\n");
    return 0;
}
