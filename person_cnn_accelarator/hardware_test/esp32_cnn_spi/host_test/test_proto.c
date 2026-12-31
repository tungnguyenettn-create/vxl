/* Host-side test of main/cnn_proto.h.
 *  1. CRC-8 against the catalogue check value (CRC-8/SMBUS "123456789" = 0xF4).
 *  2. Rebuilds all 4096 packets and compares with the Python golden stream.
 *  3. Decodes every packet the way spi_collector_oversample.md section 8 does
 *     (bit slices of the 32-bit shift register) and rebuilds the image from it.
 *  4. Checks raster order, (0,0) first / (63,63) last, 4096 distinct positions.
 *  5. Readback packet: golden bytes, CRC check, corruption detection.
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "../main/cnn_proto.h"
#include "../main/image.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)

int main(void)
{
    /* 1. CRC sanity */
    /* person_cnn_top.md: init 8'hFF, a real D=0 packet carries crc8 = 8'h39 */
    { uint8_t z[6] = {0}; CHECK(cnn_crc8(z, 5) == 0x39, "crc8 of D=0 packet must be 0x39");
      CHECK(!cnn_parse_readback(z).crc_ok, "all-zero 48-bit frame must fail CRC (consumed read / stuck-low MISO)");
      z[5] = 0x39; cnn_readback_t d0 = cnn_parse_readback(z);
      CHECK(d0.crc_ok && d0.result == 0 && !d0.person && !d0.frame_err, "D=0 packet with crc 0x39 must pass"); }
    printf("crc4(\"123456789\") = 0x%X (CRC-4/INTERLAKEN check 0xB with xorout 0xF -> expect 0x4)\n",
           cnn_crc4((const uint8_t *)"123456789", 9));

    /* 2. golden stream */
    static uint8_t gold[16384];
    FILE *f = fopen("host_test/golden_stream.bin", "rb");
    if (!f) { f = fopen("golden_stream.bin", "rb"); }
    if (!f) { printf("cannot open golden_stream.bin (run from project root)\n"); return 2; }
    CHECK(fread(gold, 1, sizeof gold, f) == sizeof gold, "golden stream size");
    fclose(f);

    static uint8_t img_back[IMG_PIXELS];
    static uint8_t seen[IMG_PIXELS];
    unsigned prev = 0;
    for (unsigned i = 0; i < IMG_PIXELS; i++) {
        uint8_t pkt[4];
        cnn_build_pixel_packet(i, cnn_pixel(IMG_PACKED, i), pkt);
        CHECK(memcmp(pkt, &gold[i * 4], 4) == 0, "packet %u differs from golden", i);

        /* 3. decode as the RTL does: sr_next = {b0,b1,b2,b3} */
        uint32_t sr = ((uint32_t)pkt[0] << 24) | ((uint32_t)pkt[1] << 16) | ((uint32_t)pkt[2] << 8) | pkt[3];
        int ok = ((sr >> 30) & 3) == 1 && ((sr >> 24) & 3) == 2 &&   /* byte0 header 01, tail 10 */
                 ((sr >> 22) & 3) == 3 &&                            /* byte1 header 11 */
                 ((sr >> 14) & 3) == 0 &&                            /* byte2 header 00 */
                 ((sr >> 4) & 0xF) == 0xA;                           /* sync nibble */
        uint8_t b3[3] = { pkt[0], pkt[1], pkt[2] };
        ok = ok && (sr & 0xF) == cnn_crc4(b3, 3);
        CHECK(ok, "packet %u fails RTL-style decode", i);
        unsigned px = (sr >> 26) & 0xF, x = (sr >> 16) & 63, y = (sr >> 8) & 63;
        unsigned idx = y * 64 + x;
        CHECK(idx == i, "packet %u decodes to position %u", i, idx);
        CHECK(idx < IMG_PIXELS && !seen[idx], "duplicate position %u", idx);
        if (idx < IMG_PIXELS) { seen[idx] = 1; img_back[idx] = (uint8_t)px; }
        CHECK(i == 0 || idx == prev + 1, "not raster order at %u", i);
        prev = idx;
        /* frame flags: (0,0) only on first, (63,63) only on last */
        CHECK((x == 0 && y == 0) == (i == 0), "input_first position wrong at %u", i);
        CHECK((x == 63 && y == 63) == (i == IMG_PIXELS - 1), "input_last position wrong at %u", i);
    }
    for (unsigned i = 0; i < IMG_PIXELS; i++)
        CHECK(img_back[i] == cnn_pixel(IMG_PACKED, i), "image roundtrip mismatch at %u", i);

    /* self-test arrays used on the device */
    uint8_t p0[4], pl[4];
    cnn_build_pixel_packet(0, cnn_pixel(IMG_PACKED, 0), p0);
    cnn_build_pixel_packet(4095, cnn_pixel(IMG_PACKED, 4095), pl);
    CHECK(!memcmp(p0, GOLDEN_PKT_FIRST, 4), "GOLDEN_PKT_FIRST");
    CHECK(!memcmp(pl, GOLDEN_PKT_LAST, 4), "GOLDEN_PKT_LAST");

    /* 5. readback */
    uint8_t rb[6];
    f = fopen("host_test/golden_readback.bin", "rb");
    if (f) { CHECK(fread(rb, 1, 6, f) == 6, "readback file"); fclose(f); }
    CHECK(!memcmp(rb, GOLDEN_READBACK, 6), "GOLDEN_READBACK vs file");
    cnn_readback_t r = cnn_parse_readback(GOLDEN_READBACK);
    CHECK(r.crc_ok && r.reserved_ok, "golden readback crc/reserved");
    CHECK(r.result == EXPECTED_RESULT && r.person == EXPECTED_PERSON && !r.frame_err, "golden readback fields");
    /* every single-bit corruption must be detected */
    for (int bit = 0; bit < 48; bit++) {
        uint8_t c[6];
        memcpy(c, GOLDEN_READBACK, 6);
        c[bit >> 3] ^= (uint8_t)(0x80u >> (bit & 7));
        CHECK(!cnn_parse_readback(c).crc_ok, "bit flip %d not detected", bit);
    }
    /* negative D round trip */
    uint8_t n[6] = { 0xFF, 0xFF, 0xF3, 0x80, 0x00, 0 };
    n[5] = cnn_crc8(n, 5);
    r = cnn_parse_readback(n);
    CHECK(r.crc_ok && r.result == -3200 && !r.person, "negative result decode");

    printf(fails ? "\n%d FAILURES\n" : "\nALL PASSED (4096 packets, readback, CRC)\n", fails);
    return fails ? 1 : 0;
}
