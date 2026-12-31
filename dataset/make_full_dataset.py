#!/usr/bin/env python3
"""Assemble one unified ImageFolder dataset (64x64 grayscale) for training.

Hard-links (same filesystem) so it costs almost no disk space; use
`rsync -aL` / `cp -rL` to copy real files to the training machine.

Sources merged:
    data/{train,val}/{person,no_person}               -> vww_*   (Visual Wake Words)
    data_wakevision/{train,val}/{person,no_person}    -> wv_*    (Wake Vision)
    human_detection_dataset_split/{person,no_person}  -> hd_*    (mixed into train)
    data_extra/faces/{person,no_person}               -> lfw_*   (mixed into train)
    data_extra/scenes/no_person                       -> sun_*   (mixed into train)

Output:
    <out>/train/{person,no_person}/
    <out>/val/{person,no_person}/
    (no test split; all sources are mixed into train)
"""
import argparse
import os
import shutil
from pathlib import Path


def add_tree(src_dir, dst_dir, prefix, counts, split, cls, dry=False):
    src_dir = Path(src_dir)
    if not src_dir.is_dir():
        print(f"  (missing {src_dir}, skipped)")
        return
    dst_dir = Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in sorted(src_dir.iterdir()):
        if not p.is_file():
            continue
        name = f"{prefix}_{p.name}"
        dst = dst_dir / name
        if dst.exists():
            n += 1
            continue
        if not dry:
            try:
                os.link(p, dst)
            except OSError:
                shutil.copy2(p, dst)
        n += 1
    counts[f"{split}/{cls}"] = counts.get(f"{split}/{cls}", 0) + n
    print(f"  {split}/{cls:<10} +{n:6d}  <- {src_dir} ({prefix})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="sw/ directory containing the datasets")
    ap.add_argument("--out", default="dataset_full")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(args.root)
    out = root / args.out
    counts = {}
    total = 0
    print(f"building {out} ...")
    # VWW split
    for split, prefix in (("train", "vww"), ("val", "vww")):
        for cls in ("person", "no_person"):
            add_tree(root / "data" / split / cls, out / split / cls, prefix,
                     counts, split, cls, args.dry_run)
    # Wake Vision split
    for split, prefix in (("train", "wv"), ("val", "wv")):
        for cls in ("person", "no_person"):
            add_tree(root / "data_wakevision" / split / cls, out / split / cls, prefix,
                     counts, split, cls, args.dry_run)
    # Human detection 921 images (CCTV-like) -> mixed into train
    for cls in ("person", "no_person"):
        add_tree(root / "human_detection_dataset_split" / cls, out / "train" / cls, "hd",
                 counts, "train", cls, args.dry_run)
    # Optional extra domain sources (faces / indoor scenes) -> train
    extra = root / "data_extra"
    for src, prefix in (("faces", "lfw"), ("scenes", "sun")):
        for cls in ("person", "no_person"):
            add_tree(extra / src / cls, out / "train" / cls, prefix,
                     counts, "train", cls, args.dry_run)

    print("\ncounts:")
    for k in sorted(counts):
        print(f"  {k:<18} {counts[k]}")
        if k.startswith(("train/", "val/", "test/")):
            total += counts[k]
    print(f"  total train+val    {total}")


if __name__ == "__main__":
    main()
