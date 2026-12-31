#!/bin/sh
# Build main/main.c against stub ESP-IDF headers + the FPGA behavioural model and run all modes.
cd "$(dirname "$0")/.." || exit 1
OUT=${TMPDIR:-/tmp}/cnn_sim
mkdir -p "$OUT"
gcc -std=gnu11 -Wall -Wextra -Wno-unused-parameter -O1 -Ihost_test/stubs -Imain \
    -o "$OUT/sim_fpga" host_test/sim_fpga.c main/main.c || exit 1
rc=0
for m in 0 1 2 3 4 5 6; do
  echo "================ mode $m ================"
  out=$("$OUT/sim_fpga" $m) || rc=1
  echo "$out"
  echo "$out" | grep -q "PASS: result" || { echo "main.c did not report PASS in mode $m"; rc=1; }
done
[ $rc -eq 0 ] && echo "ALL MODES OK" || echo "SOME MODES FAILED"
exit $rc
