/* Wire protocol of person_cnn_top (v2): spi_collector_oversample.v and
 * spi_result_sender.v.  Pure C, no ESP-IDF dependency, so it can be built and
 * tested on a PC (see test/).
 *
 * Frame (single shared chip select, SPI mode 0, MSB first):
 *   1. header       : CS low,  8 SCK, MOSI = 0xA5
 *   2. 4096 packets : CS low, 32 SCK each, raster order (0,0) ... (63,63)
 *                     byte0 {01, pixel[3:0], 10}
 *                     byte1 {11, pos_x[5:0]}
 *                     byte2 {00, pos_y[5:0]}
 *                     byte3 {1010, crc4(byte0..2)}
 *   3. readback     : after spi_result_ready = 1, CS low, exactly 48 SCK, MISO =
 *                     {result[31:0], person, frame_err, 6'b0, crc8(bits 47..8)}
 */
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

#define CNN_HEADER      0xA5u
#define CNN_IMG_W       64
#define CNN_IMG_H       64
#define CNN_IMG_PIXELS  (CNN_IMG_W * CNN_IMG_H)   /* 4096 */
#define CNN_PERSON_THR  12912                      /* gap_fc.v: people = D > T */

/* CRC-4 over the 24 payload bits, poly x^4+x+1 (0x3), init 0xF, MSB first. */
static inline uint8_t cnn_crc4(const uint8_t *d, size_t n)
{
    uint8_t crc = 0x0Fu;
    for (size_t k = 0; k < n; k++) {
        for (int i = 7; i >= 0; i--) {
            uint8_t bit = (uint8_t)((d[k] >> i) & 1u);
            uint8_t msb = (uint8_t)((crc >> 3) & 1u);
            crc = (uint8_t)((crc << 1) & 0x0Fu);
            if (msb ^ bit) crc ^= 0x03u;
        }
    }
    return crc;
}

/* CRC-8 poly 0x07, init 0xFF (nonzero init: an all-zero packet fails). */
static inline uint8_t cnn_crc8(const uint8_t *d, size_t n)
{
    uint8_t crc = 0xFFu;
    for (size_t k = 0; k < n; k++) {
        for (int i = 7; i >= 0; i--) {
            uint8_t bit = (uint8_t)((d[k] >> i) & 1u);
            uint8_t msb = (uint8_t)((crc >> 7) & 1u);
            crc = (uint8_t)(crc << 1);
            if (msb ^ bit) crc ^= 0x07u;
        }
    }
    return crc;
}

/* 4-bit pixel i (= y*64 + x) from a packed image: low nibble = even i,
 * high nibble = odd i (the same packing as rx_buffer.v and the RTL TB). */
static inline uint8_t cnn_pixel(const uint8_t packed[CNN_IMG_PIXELS / 2], unsigned i)
{
    return (uint8_t)((packed[i >> 1] >> (4u * (i & 1u))) & 0x0Fu);
}

/* Build the 4-byte packet for pixel index i, sent byte0 first, MSB first. */
static inline void cnn_build_pixel_packet(unsigned i, uint8_t pix, uint8_t out[4])
{
    out[0] = (uint8_t)(0x40u | ((pix & 0x0Fu) << 2) | 0x02u);
    out[1] = (uint8_t)(0xC0u | (i & 63u));
    out[2] = (uint8_t)((i >> 6) & 63u);
    out[3] = (uint8_t)(0xA0u | cnn_crc4(out, 3));
}

/* Decoded 48-bit readback packet {result[31:0], person, frame_err, 6'b0, crc8}. */
typedef struct {
    int32_t result;       /* D = acc_fc1 - acc_fc0 */
    bool    person;       /* D > 12912 (gap_fc.v) */
    bool    frame_err;    /* sticky error seen by the collector in this frame */
    bool    crc_ok;       /* CRC-8 of the 5 first bytes matches byte 5 */
    bool    reserved_ok;  /* bits 13:8 are zero */
} cnn_readback_t;

static inline cnn_readback_t cnn_parse_readback(const uint8_t b[6])
{
    cnn_readback_t r;
    uint32_t u = ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) |
                 ((uint32_t)b[2] << 8)  | (uint32_t)b[3];
    r.result      = (int32_t)u;
    r.person      = ((b[4] >> 7) & 1u) != 0;
    r.frame_err   = ((b[4] >> 6) & 1u) != 0;
    r.reserved_ok = (b[4] & 0x3Fu) == 0;
    r.crc_ok      = cnn_crc8(b, 5) == b[5];
    return r;
}

/* One-line protocol description, defined in cnn_proto.c. */
const char *cnn_proto_version(void);
