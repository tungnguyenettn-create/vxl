#!/bin/sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STUBS_LOCAL="$ROOT/host_test/stubs"
STUBS_SHARED="$ROOT/../esp32_cnn_spi/host_test/stubs"
OUT="${TMPDIR:-/tmp}/esp32_cam_bench_tests"
mkdir -p "$OUT"

echo "=== [1/4] test_gen_golden_v2.py ==="
python3 -m unittest "$ROOT/host_test/test_gen_golden_v2.py" -v

echo "=== [2/4] test_proto_and_spi.c ==="
gcc -std=gnu11 -Wall -Wextra -Wno-unused-parameter \
    -I"$STUBS_LOCAL" -I"$STUBS_SHARED" -I"$ROOT/src" \
    -o "$OUT/test_proto_and_spi" \
    "$ROOT/host_test/test_proto_and_spi.c" "$ROOT/src/fpga_spi.c"
"$OUT/test_proto_and_spi"

echo "=== [3/4] test_cam_preproc.c ==="
gcc -std=gnu11 -Wall -Wextra -DCAM_PREPROC_HOST_TEST \
    -I"$ROOT/src" \
    -o "$OUT/test_cam_preproc" \
    "$ROOT/host_test/test_cam_preproc.c" "$ROOT/src/cam_preproc.c"
"$OUT/test_cam_preproc"

echo "=== [4/4] test_bench_runner.c ==="
gcc -std=gnu11 -Wall -Wextra -DBENCH_RUNNER_HOST_TEST -DCAM_PREPROC_HOST_TEST \
    -I"$STUBS_LOCAL" -I"$STUBS_SHARED" -I"$ROOT/src" \
    -o "$OUT/test_bench_runner" \
    "$ROOT/host_test/test_bench_runner.c" "$ROOT/src/bench_runner.c" "$ROOT/src/cam_preproc.c"
"$OUT/test_bench_runner"

echo "ALL FIRMWARE HOST TESTS OK"
