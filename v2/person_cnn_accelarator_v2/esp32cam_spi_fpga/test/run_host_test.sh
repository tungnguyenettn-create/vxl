#!/bin/sh
# Desktop test of the firmware logic (no ESP32 needed):
#   1. regenerate the Pillow reference vectors (needs python3 + numpy + Pillow)
#   2. compile cnn_proto.c + fpga_spi.c + frame_prep.c with the test model
#   3. run test/host_main.c against the behavioural person_cnn_top model
set -e
cd "$(dirname "$0")/.."
python3 test/gen_vectors.py
CC=${CC:-gcc}
$CC -std=gnu17 -O2 -Wall -Wextra -Isrc -Itest/stubs -DSPICAM_HOST_TEST=1 \
    test/host_main.c src/cnn_proto.c src/fpga_spi.c src/frame_prep.c \
    -lm -o "${TMPDIR:-/tmp}/spicam_host"
[ -d test/vectors ] && cd . && exec "${TMPDIR:-/tmp}/spicam_host"
