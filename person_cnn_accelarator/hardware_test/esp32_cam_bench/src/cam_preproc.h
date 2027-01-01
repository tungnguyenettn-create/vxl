#pragma once
#include <stdbool.h>
#include <stdint.h>

#ifndef CAM_PREPROC_HOST_TEST
#include "esp_err.h"
#endif

#define CAM_RAW_W          160
#define CAM_RAW_H          120
#define CAM_RAW_LEN        (CAM_RAW_W * CAM_RAW_H)
#define CAM_OUT_W          64
#define CAM_OUT_H          64
#define CAM_PACKED64_LEN   ((CAM_OUT_W * CAM_OUT_H) / 2)

typedef enum {
    CAM_PREPROC_BASELINE = 0,
    CAM_PREPROC_TOPCUT_NORM = 1,
} cam_preproc_mode_t;

const char *cam_preproc_name(cam_preproc_mode_t m);
bool cam_preproc_parse(const char *s, cam_preproc_mode_t *out);
void cam_preproc_gray160x120_to_packed64(const uint8_t *raw,
                                         cam_preproc_mode_t mode,
                                         uint8_t packed_out[CAM_PACKED64_LEN]);

bool cam_hw_capture_raw(uint8_t raw_out[CAM_RAW_LEN]);

#ifndef CAM_PREPROC_HOST_TEST
esp_err_t cam_hw_init(void);
void cam_hw_deinit(void);
#endif
