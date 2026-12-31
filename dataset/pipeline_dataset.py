"""
pipeline_data.py -- Tiền xử lý dữ liệu từ /human_detection_dataset/{0,1}
sang cấu trúc ImageFolder chuẩn cho train_bnn.py:
    data/
      ├── train/
      │   ├── no_person/  (từ thư mục 0 -> class index 0)
      │   └── person/     (từ thư mục 1 -> class index 1)
      └── val/
          ├── no_person/
          └── person/

Cách chạy:
    python pipeline_data.py --src /human_detection_dataset --dst data --val-split 0.2
"""

import argparse
import os
import random
from pathlib import Path
from PIL import Image, ImageOps

VALID_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}

# Mapping bắt buộc: "no_person" đứng trước "person" theo bảng chữ cái
# để ImageFolder gán no_person = 0 và person = 1.
CLASS_MAP = {
    "no_person": "no_person",
    "person": "person",
}


def process_and_save(src_path: Path, dst_path: Path, size: int = 64) -> bool:
    try:
        with Image.open(src_path) as img:
            # Sửa hướng xoay nếu ảnh chụp từ điện thoại/camera có EXIF orientation
            img = ImageOps.exif_transpose(img)
            # Chuyển về ảnh xám 8-bit (uint8, dải giá trị 0..255)
            img_gray = img.convert("L")
            # Resize về 64x64 bằng BOX filter (khớp với InterpolationMode.BOX trong train_bnn.py)
            img_resized = img_gray.resize((size, size), resample=Image.Resampling.BOX)
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            img_resized.save(dst_path, format="JPEG", quality=95)
        return True
    except Exception as e:
        print(f"[BỎ QUA] Lỗi khi đọc file {src_path}: {e}")
        return False


def main():
    ap = argparse.ArgumentParser(description="Preprocess dataset for Micro-BNN training")
    ap.add_argument("--src", default="human_detection_dataset", help="Thư mục dataset gốc chứa /0 và /1")
    ap.add_argument("--dst", default="data", help="Thư mục đầu ra cho train_bnn.py")
    ap.add_argument("--val-split", type=float, default=0.2, help="Tỷ lệ tập validation (mặc định: 0.2)")
    ap.add_argument("--size", type=int, default=64, help="Kích thước ảnh vuông đầu ra (mặc định: 64)")
    ap.add_argument("--seed", type=int, default=42, help="Random seed để chia tập dữ liệu cố định")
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
            raise FileNotFoundError(f"Thiếu thư mục con bắt buộc: {class_dir}")

        files = sorted([
            p for p in class_dir.iterdir()
            if p.is_file() and p.suffix.lower() in VALID_EXTS
        ])
        if not files:
            print(f"[CẢNH BÁO] Không tìm thấy ảnh hợp lệ trong {class_dir}")
            continue

        rng.shuffle(files)
        val_count = int(len(files) * args.val_split)
        splits = {
            "val": files[:val_count],
            "train": files[val_count:],
        }

        for split_name, split_files in splits.items():
            for idx, src_file in enumerate(split_files):
                # Đổi tên file chuẩn hóa tránh trùng tên hoặc ký tự đặc biệt
                out_name = f"{target_name}_{idx:06d}.jpg"
                dst_file = dst_root / split_name / target_name / out_name
                if process_and_save(src_file, dst_file, size=args.size):
                    stats[split_name][target_name] += 1

    print("\n=== HOÀN TẤT TIỀN XỬ LÝ DỮ LIỆU ===")
    print(f"Thư mục đầu ra : {dst_root.resolve()}")
    print(f"Train          : no_person = {stats['train']['no_person']}, person = {stats['train']['person']}")
    print(f"Val            : no_person = {stats['val']['no_person']}, person = {stats['val']['person']}")
    print("\nLệnh chạy bước tiếp theo:")
    print(f"  python train_bnn.py --data {args.dst} --epochs 100 --out ../build")


if __name__ == "__main__":
    main()
