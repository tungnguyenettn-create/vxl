#!/usr/bin/env python3
"""Stream Wake Vision parquet shards -> 64x64 grayscale ImageFolder dataset.

Each shard is downloaded, converted, and the raw parquet is deleted, so disk
use stays bounded (~1-2 GB of temp files) while building a large dataset.

Output:
    <out>/<split>/person/wvNNNN_person_MMMMM.jpg
    <out>/<split>/no_person/wvNNNN_no_person_MMMMM.jpg

The split folder is `val` for the Wake Vision `validation` split and `train`
for `train_quality`. Re-running skips shards that already have a .done marker.

Examples:
    python build_wakevision.py --split validation --shards 0:11
    python build_wakevision.py --split train_quality --shards 0:30 --workers 4
"""
import argparse
import io
import json
import os
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image, ImageOps

HF_API = "https://huggingface.co/api/datasets/Harvard-Edge/Wake-Vision/parquet"


def get_urls(split):
    with urllib.request.urlopen(HF_API, timeout=60) as r:
        data = json.load(r)
    return data["default"][split]


def download(url, part, final):
    if final.exists() and final.stat().st_size > 0:
        return True
    if part.exists() and part.stat().st_size > 0:
        r = subprocess.run(["curl", "-sL", "--fail", "-C", "-", "-o", str(part), url])
        if r.returncode == 0:
            os.replace(part, final)
            return True
        part.unlink(missing_ok=True)
    r = subprocess.run(["curl", "-sL", "--fail", "-o", str(part), url])
    if r.returncode != 0:
        return False
    os.replace(part, final)
    return True


def convert_shard(shard_idx, path, out_split_dir, size):
    pf = pq.ParquetFile(path)
    counts = {"person": 0, "no_person": 0, "skipped": 0}
    for batch in pf.iter_batches(batch_size=128, columns=["image", "person", "filename"]):
        images = batch.column("image").field("bytes").to_pylist()
        persons = batch.column("person").to_pylist()
        for k, (raw, label) in enumerate(zip(images, persons)):
            cls = "person" if int(label) == 1 else "no_person"
            try:
                im = Image.open(io.BytesIO(raw))
                im = ImageOps.exif_transpose(im).convert("L")
                if im.size != (size, size):
                    im = im.resize((size, size), resample=Image.Resampling.BOX)
                d = out_split_dir / cls
                d.mkdir(parents=True, exist_ok=True)
                im.save(d / f"wv{shard_idx:04d}_{cls}_{counts[cls]:05d}.jpg",
                        format="JPEG", quality=95)
                counts[cls] += 1
            except Exception as exc:  # noqa: BLE001
                counts["skipped"] += 1
                if counts["skipped"] <= 3:
                    print(f"[shard {shard_idx}] skip image: {exc}", flush=True)
    return counts


def worker(shard_idx, url, args):
    done_dir = Path(args.out) / "_done"
    done_dir.mkdir(parents=True, exist_ok=True)
    marker = done_dir / f"{args.split}_{shard_idx:04d}.done"
    if marker.exists():
        return shard_idx, None
    tmp_dir = Path(args.out) / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    part = tmp_dir / f"{args.split}_{shard_idx:04d}.parquet.part"
    final = tmp_dir / f"{args.split}_{shard_idx:04d}.parquet"

    t0 = time.time()
    if not download(url, part, final):
        return shard_idx, {"error": "download failed"}
    t1 = time.time()
    out_split = Path(args.out) / ("val" if args.split == "validation" else "train")
    counts = convert_shard(shard_idx, final, out_split, args.size)
    final.unlink(missing_ok=True)
    marker.write_text(json.dumps(counts))
    counts["download_s"] = round(t1 - t0, 1)
    counts["convert_s"] = round(time.time() - t1, 1)
    return shard_idx, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["validation", "train_quality"], default="validation")
    ap.add_argument("--shards", default="0:11", help="start:end shard range (end exclusive)")
    ap.add_argument("--out", default="data_wakevision")
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    urls = get_urls(args.split)
    a, b = args.shards.split(":")
    a, b = int(a), int(b)
    b = min(b, len(urls))
    todo = list(range(a, b))
    print(f"split={args.split} shards {a}:{b} of {len(urls)}  workers={args.workers}", flush=True)

    totals = {"person": 0, "no_person": 0, "skipped": 0}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(worker, i, urls[i], args): i for i in todo}
        for fut in as_completed(futs):
            i, res = fut.result()
            if res is None:
                print(f"shard {i:04d}: already done", flush=True)
            elif "error" in res:
                print(f"shard {i:04d}: {res['error']}", file=sys.stderr, flush=True)
            else:
                totals["person"] += res["person"]
                totals["no_person"] += res["no_person"]
                totals["skipped"] += res["skipped"]
                print(f"shard {i:04d}: person={res['person']} no_person={res['no_person']} "
                      f"skip={res['skipped']} dl={res['download_s']}s cv={res['convert_s']}s",
                      flush=True)

    print(f"done in {time.time() - t0:.0f}s: person={totals['person']} "
          f"no_person={totals['no_person']} skipped={totals['skipped']}", flush=True)


if __name__ == "__main__":
    main()
