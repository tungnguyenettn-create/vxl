"""
coco_pipeline.py -- Tiền xử lý dữ liệu Visual Wake Words (vw_coco2014_96 / vw_2014_96)
từ cấu trúc {non_person, person} sang cấu trúc ImageFolder chuẩn cho train_bnn.py:
    data/
      ├── train/
      │   ├── no_person/  (từ thư mục non_person -> class index 0)
      │   └── person/     (từ thư mục person     -> class index 1)
      └── val/
          ├── no_person/
          └── person/

Cách chạy:
    python coco_pipeline.py --src ../human_detection_dataset/vw_coco2014_96 --dst data --val-split 0.2
"""

import argparse
import random
from pathlib import Path
from PIL import Image, ImageOps

VALID_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}

# Ánh xạ tên thư mục gốc của VWW sang tên chuẩn của train_bnn.py
# "no_person" đứng trước "person" theo bảng chữ cái -> class index 0 và 1.
CLASS_MAP = {
    "non_person": "no_person",
    "person": "person",
}


def process_and_save(src_path: Path, dst_path: Path, size: int = 64) -> bool:
    try:
        with Image.open(src_path) as img:
            img = ImageOps.exif_transpose(img)
            # Chuyển về ảnh xám 8-bit (uint8, 0..255)
            img_gray = img.convert("L")
            # Resize về 64x64 bằng BOX filter
            img_resized = img_gray.resize((size, size), resample=Image.Resampling.BOX)
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            img_resized.save(dst_path, format="JPEG", quality=95)
        return True
    except Exception as e:
        print(f"[BỎ QUA] Lỗi khi đọc file {src_path}: {e}")
        return False


def main():
    ap = argparse.ArgumentParser(description="Preprocess Visual Wake Words dataset for Micro-BNN training")
    ap.add_argument(
        "--src",
        default="vw_coco2014_96",
        help="Thư mục giải nén VWW chứa /non_person và /person",
    )
    ap.add_argument("--dst", default="data", help="Thư mục đầu ra cho train_bnn.py")
    ap.add_argument("--val-split", type=float, default=0.2, help="Tỷ lệ tập validation (mặc định: 0.2)")
    ap.add_argument("--size", type=int, default=64, help="Kích thước ảnh vuông đầu ra (mặc định: 64)")
    ap.add_argument("--seed", type=int, default=42, help="Random seed để chia tập dữ liệu cố định")
    ap.add_argument(
        "--max-per-class",
        type=int,
        default=0,
        help="Giới hạn số lượng ảnh tối đa mỗi lớp nếu muốn train nhanh (0 = lấy toàn bộ ~115k ảnh)",
    )
    args = ap.parse_args()

    src_root = Path(args.src)
    dst_root = Path(args.dst)

    if not src_root.exists():
        raise FileNotFoundError(f"Không tìm thấy thư mục nguồn: {src_root}")

    rng = random.Random(args.seed)
    stats = {"train": {"no_person": 0, "person": 0}, "val": {"no_person": 0, "person": 0}}

    for raw_label, target_name in CLASS_MAP.items():
        class_dir = src_root / raw_label
        if not class_dir.is_dir():
            raise FileNotFoundError(
                f"Thiếu thư mục con '{raw_label}' trong {src_root}. "
                f"Hãy kiểm tra lại đường dẫn thư mục giải nén VWW."
            )

        # Dùng rglob để hỗ trợ cả trường hợp ảnh nằm trong các thư mục con (như train/val nếu có)
        files = sorted([
            p for p in class_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in VALID_EXTS
        ])
        if not files:
            print(f"[CẢNH BÁO] Không tìm thấy ảnh hợp lệ trong {class_dir}")
            continue

        rng.shuffle(files)
        if args.max_per_class > 0:
            files = files[:args.max_per_class]

        val_count = int(len(files) * args.val_split)
        splits = {
            "val": files[:val_count],
            "train": files[val_count:],
        }

        print(f"Đang xử lý lớp '{raw_label}' -> '{target_name}' ({len(files)} ảnh)...")
        for split_name, split_files in splits.items():
            for idx, src_file in enumerate(split_files):
                out_name = f"vww_{target_name}_{idx:06d}.jpg"
                dst_file = dst_root / split_name / target_name / out_name
                if process_and_save(src_file, dst_file, size=args.size):
                    stats[split_name][target_name] += 1

    print("\n=== HOÀN TẤT TIỀN XỬ LÝ VISUAL WAKE WORDS ===")
    print(f"Thư mục đầu ra : {dst_root.resolve()}")
    print(f"Train          : no_person = {stats['train']['no_person']}, person = {stats['train']['person']}")
    print(f"Val            : no_person = {stats['val']['no_person']}, person = {stats['val']['person']}")
    print("\nLệnh chạy bước tiếp theo:")
    print(f"  python train_bnn.py --data {args.dst} --epochs 100 --out out")


if __name__ == "__main__":
    main()