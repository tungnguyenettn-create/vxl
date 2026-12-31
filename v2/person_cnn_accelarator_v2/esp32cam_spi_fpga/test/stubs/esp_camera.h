#pragma once
#include <stdint.h>
#include <stddef.h>
#include "esp_err.h"
typedef enum { PIXFORMAT_GRAYSCALE = 3 } pixformat_t;
typedef enum { FRAMESIZE_QVGA = 6, FRAMESIZE_VGA = 8 } framesize_t;
typedef enum { CAMERA_GRAB_WHEN_EMPTY = 0, CAMERA_GRAB_LATEST = 1 } camera_grab_mode_t;
typedef enum { CAMERA_FB_IN_PSRAM = 0, CAMERA_FB_IN_DRAM = 1 } camera_fb_location_t;
typedef struct {
    int pin_pwdn, pin_reset, pin_xclk, pin_sccb_sda, pin_sccb_scl;
    int pin_d7, pin_d6, pin_d5, pin_d4, pin_d3, pin_d2, pin_d1, pin_d0;
    int pin_vsync, pin_href, pin_pclk;
    int xclk_freq_hz;
    int ledc_timer, ledc_channel;
    pixformat_t pixel_format;
    framesize_t frame_size;
    int jpeg_quality;
    size_t fb_count;
    camera_fb_location_t fb_location;
    camera_grab_mode_t grab_mode;
} camera_config_t;
typedef struct {
    uint8_t *buf; size_t len; size_t width, height; pixformat_t format;
} camera_fb_t;
typedef struct { int PID; } sensor_id_dummy_t;
typedef struct {
    sensor_id_dummy_t id;
    int (*set_framesize)(void *s, framesize_t f);
    int (*set_pixformat)(void *s, pixformat_t p);
} sensor_t;
esp_err_t esp_camera_init(const camera_config_t *c);
camera_fb_t *esp_camera_fb_get(void);
void esp_camera_fb_return(camera_fb_t *fb);
sensor_t *esp_camera_sensor_get(void);
#define OV2640_PID 0x26
#define LEDC_TIMER_0 0
#define LEDC_CHANNEL_0 0
