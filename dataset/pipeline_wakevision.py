"""
pipeline_wakevision.py -- Convert Wake Vision parquet shards to the same
ImageFolder layout used by qnn/main.py:

    <dst>/<split>/{no_person,person}/*.jpg   (64x64 grayscale, JPEG q95)

Wake Vision (Harvard-Edge, CC-BY 4.0): binary person / non-person TinyML
dataset derived from Open Images. Parquet columns used: image, person,
filename.

Example:
    python pipeline_wakevision.py --src data_wakevision/parquet \
        --dst data_wakevision --prefix val --split val --max 0
    python pipeline_wakevision.py --src data_wakevision/parquet \
        --dst data_wakevision --prefix train --split train --max 20000
"""
import argparse
import io
import os
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image, ImageOps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data_wakevision/parquet")
    ap.add_argument("--dst", default="data_wakevision")
    ap.add_argument("--prefix", default="val", help="parquet file prefix (val or train)")
    ap.add_argument("--split", default=None, help="output split folder (default = prefix mapped to val/train)")
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--max", type=int, default=0, help="max images per class (0 = all found)")
    args = ap.parse_args()

    split = args.split or ("val" if args.prefix.startswith("val") else "train")
    files = sorted(Path(args.src).glob(f"{args.prefix}_*.parquet"))
    if not files:
        raise SystemExit(f"no {args.prefix}_*.parquet in {args.src}")
    print(f"{len(files)} shards -> {args.dst}/{split}", flush=True)

    per_class_max = args.max // 2 if args.max else 0
    seen = set()
    stats = {"person": 0, "no_person": 0, "total": 0, "skipped": 0}

    for f in files:
        if per_class_max and stats["person"] >= per_class_max and stats["no_person"] >= per_class_max:
            break
        # cap each class independently when --max is given
        if args.max and stats["total"] >= args.max:
            break
        print(f"reading {f.name} ({f.stat().st_size // (1024 * 1024)} MB)", flush=True)
        # convert_shard checks a single global counter; enforce per-class cap here
        pf = pq.ParquetFile(f)
        for batch in pf.iter_batches(batch_size=128, columns=["image", "person", "filename"]):
            if args.max and stats["total"] >= args.max:
                break
            images = batch.column("image").field("bytes").to_pylist()
            persons = batch.column("person").to_pylist()
            names = batch.column("filename").to_pylist()
            for raw, label, name in zip(images, persons, names):
                if args.max and stats["total"] >= args.max:
                    break
                cls = "person" if int(label) == 1 else "no_person"
                if per_class_max and stats[cls] >= per_class_max:
                    continue
                key = name or f"{f.name}:{stats['total']}"
                if key in seen:
                    continue
                seen.add(key)
                try:
                    im = Image.open(io.BytesIO(raw))
                    im = ImageOps.exif_transpose(im).convert("L")
                    if im.size != (args.size, args.size):
                        im = im.resize((args.size, args.size), resample=Image.Resampling.BOX)
                    out_dir = Path(args.dst) / split / cls
                    out_dir.mkdir(parents=True, exist_ok=True)
                    im.save(out_dir / f"wv_{cls}_{stats[cls]:07d}.jpg", format="JPEG", quality=95)
                    stats[cls] += 1
                    stats["total"] += 1
                except Exception as exc:  # noqa: BLE001
                    stats["skipped"] += 1
                    if stats["skipped"] <= 5:
                        print(f"[skip] {f.name} name={name}: {exc}", flush=True)
                if stats["total"] and stats["total"] % 2000 == 0:
                    print(f"  {stats['total']} images: person={stats['person']} "
                          f"no_person={stats['no_person']} skipped={stats['skipped']}", flush=True)

    print(f"done: total={stats['total']} person={stats['person']} "
          f"no_person={stats['no_person']} skipped={stats['skipped']}")
    print(f"output: {Path(args.dst).resolve()}/{split}")


if __name__ == "__main__":
    main()
