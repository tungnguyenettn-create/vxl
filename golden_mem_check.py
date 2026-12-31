#!/usr/bin/env python3
"""Check the .mem test vectors written by golden_model_mem.py against golden_model.ipynb.

For every <id>_in.mem in the vector directory, this script:

  1. executes the reference cells of golden_model.ipynb (checkpoint, pow2 weights,
     folded BatchNorm, and its integer golden_forward with mode='fixed'),
  2. reads the pixels from <id>_in.mem,
  3. recomputes every intermediate value with the notebook model,
  4. compares it with the exported .mem files.

Compared per image:
    <id>_acc_L0..L4.mem   signed 24-bit accumulators (before requant)
    <id>_out_L0..L4.mem   unsigned 6-bit activations (after pool when the layer pools)
    <id>_fc.mem           S[0..C-1] unsigned 16-bit, then acc_fc0, acc_fc1, D signed 32-bit

The output JSON is {image_id: number_of_mismatched_values}, where the count is the sum
over all compared files for that image. A value of 0 means the exported vector is
bit-exact against the notebook reference.
"""

import argparse
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# Notebook cells needed by golden_forward: imports/constants, checkpoint, pow2 weights,
# activation clips, folded BatchNorm, and the golden_forward definition.
NOTEBOOK_CELLS = (1, 3, 7, 10, 12, 14)


def read_mem(path):
    with open(path, "r", encoding="utf-8") as f:
        return np.array([int(line.strip(), 16) for line in f if line.strip()], dtype=np.int64)


def sign_extend(values, bits):
    values = np.asarray(values, dtype=np.int64)
    return np.where(values >= (1 << (bits - 1)), values - (1 << bits), values)


def load_notebook_reference(commit_folder, notebook_path):
    """Execute the reference notebook cells and return their namespace."""
    os.chdir(commit_folder)
    if commit_folder not in sys.path:
        sys.path.insert(0, commit_folder)
    with open(notebook_path, "r", encoding="utf-8") as f:
        notebook = json.load(f)

    namespace = {}
    for index in NOTEBOOK_CELLS:
        source = "".join(notebook["cells"][index]["source"])
        code = compile(source, f"golden_model.ipynb[cell {index}]", "exec")
        exec(code, namespace)
    return namespace


def count_mismatch(reference, exported):
    reference = np.asarray(reference, dtype=np.int64).ravel()
    exported = np.asarray(exported, dtype=np.int64).ravel()
    if reference.shape != exported.shape:
        raise ValueError(f"size mismatch: reference {reference.shape} != exported {exported.shape}")
    return int((reference != exported).sum())


def image_ids(vector_dir):
    ids = []
    for path in glob.glob(os.path.join(vector_dir, "*_in.mem")):
        ids.append(os.path.basename(path)[: -len("_in.mem")])

    def sort_key(name):
        prefix, digits = name[:3], name[3:]
        return (prefix != "img", prefix, digits)

    return sorted(ids, key=sort_key)


def check_batch(chunk, xq, vector_dir, golden_forward, n_layers):
    """Recompute one batch with the notebook model and count per-image mismatches."""
    reference = golden_forward(xq, "fixed", trace=True)
    counts = {}
    for j, image_id in enumerate(chunk):
        mismatches = 0
        for i in range(n_layers):
            ref_acc = reference["acc"][i][j]
            exp_acc = sign_extend(read_mem(os.path.join(vector_dir, f"{image_id}_acc_L{i}.mem")), 24)
            mismatches += count_mismatch(ref_acc, exp_acc)

            ref_out = reference["out"][i][j]
            exp_out = read_mem(os.path.join(vector_dir, f"{image_id}_out_L{i}.mem"))
            mismatches += count_mismatch(ref_out, exp_out)

        ref_fc = np.r_[reference["S"][j], reference["acc_fc"][j], reference["D"][j]]
        exp_fc = sign_extend(read_mem(os.path.join(vector_dir, f"{image_id}_fc.mem")), 32)
        mismatches += count_mismatch(ref_fc, exp_fc)
        counts[image_id] = mismatches
    return counts


def main():
    parser = argparse.ArgumentParser(
        description="Compare golden_output_mem vectors with golden_model.ipynb."
    )
    parser.add_argument("--vectors", default=os.path.join(HERE, "golden_output_mem"))
    parser.add_argument("--out", default=os.path.join(HERE, "golden_mem_check.json"))
    parser.add_argument("--notebook", default=os.path.join(HERE, "golden_model.ipynb"))
    parser.add_argument("--limit", type=int, default=0, help="check only the first N images")
    parser.add_argument("--batch", type=int, default=16)
    args = parser.parse_args()

    namespace = load_notebook_reference(HERE, args.notebook)
    n_layers = namespace["nL"]

    ids = image_ids(args.vectors)
    if args.limit:
        ids = ids[: args.limit]
    if not ids:
        raise SystemExit(f"no *_in.mem files found in {args.vectors}")

    result = {}
    batch_size = max(1, args.batch)
    for start in range(0, len(ids), batch_size):
        chunk = ids[start:start + batch_size]
        xq = np.stack([
            read_mem(os.path.join(args.vectors, f"{name}_in.mem")).reshape(1, 64, 64)
            for name in chunk
        ])
        result.update(check_batch(chunk, xq, args.vectors, namespace["golden_forward"], n_layers))
        print(f"checked {start + len(chunk)}/{len(ids)}", flush=True)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
        f.write("\n")

    bad = {name: count for name, count in result.items() if count}
    print(f"images checked: {len(result)}")
    print(f"images with mismatch: {len(bad)}")
    print(f"total mismatched values: {sum(result.values())}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
