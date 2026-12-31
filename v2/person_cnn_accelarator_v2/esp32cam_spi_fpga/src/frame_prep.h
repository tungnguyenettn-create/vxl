/* Camera capture + preprocessing to the exact input format of person_cnn_top.
 *
 * The accelerator expects a 64x64 image of 4-bit grey levels:
 *
 *   packed[i >> 1] bit field 4*(i & 1)  =  pixel (i = y*64 + x), value 0..15
 *
 * The bit-exact reference pipeline (qnn/data.py, golden_model_mem.py) is
 *
 *   PIL Image.open(...).convert("L")
 *   -> Image.resize((64, 64), Image.BILINEAR)
 *   -> numpy uint8 >> 4
 *
 * frame_prep reproduces that resize with float weights computed from the same
 * formula as Pillow (precompute_coeffs + bilinear filter), so the packed image
 * is identical to the reference for the same grey frame (max |diff| = 1 LSB
 * before the >> 4, 0-1 of 4096 nibbles after it).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "cnn_proto.h"

typedef enum {
    FRAMESIZE_SMALL = 0,   /* 320x240 (QVGA)  */
    FRAMESIZE_LARGE = 1,   /* 640x480 (VGA)   */
} fp_frame_size_t;

typedef struct {
    uint16_t width;
    uint16_t height;
    uint32_t frames;       /* frames captured since init */
    uint32_t resizes;      /* frames preprocessed */
    int64_t  last_capture_us;
    int64_t  last_resize_us;
} fp_stats_t;

/* Initialise the OV2640 through esp32-camera and precompute the resize tables
 * for the chosen source size.  fb_location follows the PSRAM setting. */
esp_err_t fp_camera_init(fp_frame_size_t size);

/* Grab one grey frame and turn it into the packed 2048-byte image.
 * Returns ESP_ERR_TIMEOUT when the camera produced no frame. */
esp_err_t fp_capture_packed(uint8_t packed[CNN_IMG_PIXELS / 2], fp_stats_t *stats);

/* Preprocess an already captured grey buffer (width x height bytes).
 * Exposed for the host test and for a PC-side replay of camera dumps. */
esp_err_t fp_prepare_gray(const uint8_t *gray, int width, int height,
                          uint8_t packed[CNN_IMG_PIXELS / 2]);

/* Mirror / flip helpers (the sensor can do it, the preprocessing must agree
 * with how the model was trained; both default to off). */
void fp_set_orientation(bool hmirror, bool vflip);

/* xclk/quality knobs exposed to app_main (Kconfig defaults). */
void fp_camera_tuning(int xclk_hz);
