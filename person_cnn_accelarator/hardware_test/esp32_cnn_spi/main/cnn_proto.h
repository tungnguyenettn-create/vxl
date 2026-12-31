/* Wire protocol of person_cnn_top (spi_collector_oversample / spi_result_sender).
 * Pure C, no ESP-IDF dependency, so it can be unit-tested on a PC (see host_test/). */
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* Header sent alone in its own CS-low interval (8 SCK) before the 4096 pixel packets. */
#define CNN_HEADER 0xA5

/* Bit-serial CRC, MSB first, exactly as written in the module docs:
 * shift left, XOR poly when (shifted-out MSB ^ data bit) == 1. */
static inline uint8_t cnn_crc4(const uint8_t *d, size_t n)   /* poly 0x3, init 0xF */
{
    uint8_t crc = 0xF;
    for (size_t k = 0; k < n; k++)
        for (int i = 7; i >= 0; i--) {
            uint8_t bit = (d[k] >> i) & 1u;
            uint8_t msb = (crc >> 3) & 1u;
            crc = (uint8_t)((crc << 1) & 0xF);
            if (msb ^ bit) crc ^= 0x3;
        }
    return crc;
}

static inline uint8_t cnn_crc8(const uint8_t *d, size_t n)   /* poly 0x07, init 0xFF */
{
    uint8_t crc = 0xFF;   /* nonzero init: an all-zero 48-bit frame fails CRC */
    for (size_t k = 0; k < n; k++)
        for (int i = 7; i >= 0; i--) {
            uint8_t bit = (d[k] >> i) & 1u;
            uint8_t msb = (crc >> 7) & 1u;
            crc = (uint8_t)(crc << 1);
            if (msb ^ bit) crc ^= 0x07;
        }
    return crc;
}

/* 4-bit pixel i (= y*64 + x) from the packed image: low nibble = even i. */
static inline uint8_t cnn_pixel(const uint8_t *packed, unsigned i)
{
    return (packed[i >> 1] >> (4u * (i & 1u))) & 0xF;
}

/* Build the 4-byte image packet for pixel index i (sent MSB first, byte 0 first):
 *   byte0 {01, pixel, 10}   byte1 {11, x}   byte2 {00, y}   byte3 {1010, crc4} */
static inline void cnn_build_pixel_packet(unsigned i, uint8_t pix, uint8_t out[4])
{
    out[0] = (uint8_t)(0x40u | ((pix & 0xFu) << 2) | 0x02u);
    out[1] = (uint8_t)(0xC0u | (i & 63u));
    out[2] = (uint8_t)((i >> 6) & 63u);
    out[3] = (uint8_t)(0xA0u | cnn_crc4(out, 3));
}

/* Parsed 48-bit readback packet {result[31:0], person, frame_err, 6'b0, crc8}. */
typedef struct {
    int32_t result;
    bool person;
    bool frame_err;
    bool crc_ok;
    bool reserved_ok;   /* bits 13:8 must be zero */
} cnn_readback_t;

static inline cnn_readback_t cnn_parse_readback(const uint8_t b[6])
{
    cnn_readback_t r;
    uint32_t u = ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) | ((uint32_t)b[2] << 8) | b[3];
    r.result = (int32_t)u;
    r.person = (b[4] >> 7) & 1u;
    r.frame_err = (b[4] >> 6) & 1u;
    r.reserved_ok = (b[4] & 0x3Fu) == 0;
    r.crc_ok = cnn_crc8(b, 5) == b[5];
    return r;
}
