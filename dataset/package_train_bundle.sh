#!/usr/bin/env bash
# Build one portable archive for offline training on the lab machine.
# Output: person_cnn_train_bundle.tar.zst (+ .sha256) next to this script.
set -euo pipefail
cd "$(dirname "$0")"

STAGE="_bundle/person_cnn_train_bundle"
OUT="person_cnn_train_bundle.tar.zst"
rm -rf "$STAGE"
mkdir -p "$STAGE/runs/iter_p2w4a6_in4" "$STAGE/accelarator_scripts"

# --- code ---
cp commit_folder/main.py commit_folder/golden_model_mem.py commit_folder/golden_model_hex.py "$STAGE/"
cp pyproject.toml "$STAGE/"
cp -r commit_folder/qnn "$STAGE/qnn"
cp pipeline_dataset.py pipeline_wakevision.py build_wakevision.py make_full_dataset.py coco_pipeline.py package_train_bundle.sh finalize_bundle.sh "$STAGE/"
rm -rf "$STAGE/qnn/__pycache__"

# --- reference checkpoint ---
cp commit_folder/runs/iter_p2w4a6_in4/model.pt "$STAGE/runs/iter_p2w4a6_in4/"
cp commit_folder/runs/iter_p2w4a6_in4/float.pt "$STAGE/runs/iter_p2w4a6_in4/"
cp commit_folder/runs/iter_p2w4a6_in4/eval.json "$STAGE/runs/iter_p2w4a6_in4/"

# --- RTL export / bitstream helper scripts ---
cp commit_folder/person_cnn_accelarator/scripts/pack_rom.py "$STAGE/accelarator_scripts/"
cp commit_folder/person_cnn_accelarator/scripts/make_synthesis_ready.sh "$STAGE/accelarator_scripts/"
cp commit_folder/person_cnn_accelarator/synth/person_cnn_top/quartus_flow.tcl "$STAGE/accelarator_scripts/"

# --- dataset (dereference hardlinks -> real files) ---
echo "copying dataset ..."
mkdir -p "$STAGE/data"
rsync -aL --info=progress2 dataset_full "$STAGE/data/"

# --- counts ---
cnt() { find "$STAGE/data/dataset_full/$1/$2" -type f 2>/dev/null | wc -l; }
TR_P=$(cnt train person); TR_N=$(cnt train no_person)
VA_P=$(cnt val person);   VA_N=$(cnt val no_person)
cat > "$STAGE/README_TRAIN.md" <<EOF
# PersonCNN training bundle

Packaged: $(date -u +%Y-%m-%dT%H:%MZ)

## Dataset (64x64 grayscale JPEG, ImageFolder layout)

| split | person | no_person | total |
|---|---:|---:|---:|
| train | $TR_P | $TR_N | $((TR_P + TR_N)) |
| val   | $VA_P | $VA_N | $((VA_P + VA_N)) |

Sources (all mixed into train unless noted):
- Visual Wake Words (VWW, COCO-derived): train + val
- Wake Vision (Harvard-Edge, CC-BY 4.0, Open Images-derived): converted here to 64x64, train + val
- Human-detection CCTV-like set (921 images): mixed into train
- LFW faces (13,233 close-up faces, marcelohaps/lfw mirror): positives, mixed into train
- SUN397 shard 0 (scene negatives): no_person, mixed into train
Note: LFW is research-use; check license before redistribution.

## Environment

\`\`\`sh
python3 -m venv .venv && . .venv/bin/activate
pip install torch numpy pillow        # torch CUDA wheel if the lab box has a GPU
\`\`\`

\`pyarrow\` is only needed to rebuild from Wake Vision parquet shards, not to train.

## Train (same pipeline that produced runs/iter_p2w4a6_in4)

\`\`\`sh
python main.py all --data data/dataset_full --out runs/new_run --epochs 100 --iter-epochs 3 --threads 8
\`\`\`

Quick smoke: \`python main.py all --data data/dataset_full --out /tmp/smoke --epochs 1 --iter-epochs 1 --max-train 3000\`

Reference checkpoint (matching the current FPGA bitstream), arch 8p-16w-24-32p-32,
kept channels [8, 16, 23, 31, 29], threshold T=2688, is in \`runs/iter_p2w4a6_in4/\`.

## Back to FPGA

1. Export weights: \`python golden_model_mem.py --ckpt runs/new_run/model.pt --skip-images --skip-random --skip-verify --out-root /tmp/new_weights\`
   (golden_model_mem.py asserts threshold == HW_T=2688; update HW_T + rtl/gap_fc.v T if it changes)
2. Pack ROM: \`python pack_rom.py\` (needs weight_mem/params.json + w_L*.mem from step 1)
3. \`make_synthesis_ready.sh\`, then Quartus compile (~1 min on this laptop).
   If kept channel counts differ from [8, 16, 23, 31, 29], RTL constants must change too.
EOF

# --- archive ---
echo "packing $OUT ..."
tar -C _bundle -I 'zstd -T0 -3' -cf "$OUT" person_cnn_train_bundle
sha256sum "$OUT" > "$OUT.sha256"
ls -lh "$OUT"
cat "$OUT.sha256"
du -sh "$STAGE/data/dataset_full"
