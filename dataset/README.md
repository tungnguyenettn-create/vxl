# Dataset Download & Preprocessing Scripts

Các script tải, làm sạch và chuẩn hóa dữ liệu về định dạng **ImageFolder 64×64 grayscale** dùng chung cho `main.py` (`no_person` = 0, `person` = 1):

```text
<out>/
├── train/
│   ├── no_person/*.jpg
│   └── person/*.jpg
└── val/
    ├── no_person/*.jpg
    └── person/*.jpg
```

*(Các thư mục dữ liệu ảnh đã được đưa vào `.gitignore` để repository luôn sạch.)*

## Các script

| Script | Chức năng |
|---|---|
| `build_wakevision.py` | Tải trực tiếp từng shard parquet **Wake Vision** từ Hugging Face, chuyển sang 64×64 grayscale rồi tự xóa file parquet thô để tiết kiệm ổ đĩa. |
| `pipeline_wakevision.py` | Chuyển đổi các file parquet Wake Vision đã tải sẵn sang ImageFolder 64×64 grayscale (`JPEG q95`). |
| `coco_pipeline.py` | Tiền xử lý **Visual Wake Words** (`vw_coco2014_96` / `non_person`, `person`) sang ImageFolder 64×64 grayscale. |
| `pipeline_dataset.py` | Tiền xử lý bộ ảnh CCTV `human_detection_dataset` (`0`/`1` hoặc `no_person`/`person`) sang ImageFolder 64×64 grayscale (EXIF transpose + BOX resize). |
| `make_full_dataset.py` | Gộp các nguồn (`data`, `data_wakevision`, `human_detection_dataset_split`, `data_extra`) bằng hard-link thành một dataset thống nhất `dataset_full/`. |
| `package_train_bundle.sh` | Đóng gói code + dataset để chuyển sang máy train (Colab / GPU server). |

## Ví dụ chạy

```bash
# 1) Tải và chuyển Wake Vision (validation + train_quality)
python3 dataset/build_wakevision.py --split validation --shards 0:11 --out data_wakevision
python3 dataset/build_wakevision.py --split train_quality --shards 0:30 --workers 4 --out data_wakevision

# 2) Tiền xử lý Visual Wake Words (COCO 2014)
python3 dataset/coco_pipeline.py --src /path/to/vw_coco2014_96 --dst data --val-split 0.2

# 3) Tiền xử lý human_detection_dataset
python3 dataset/pipeline_dataset.py --src /path/to/human_detection_dataset --dst data_hd --val-split 0.2

# 4) Gộp tất cả nguồn thành dataset_full/ (chỉ dùng hard-link, gần như không tốn dung lượng)
python3 dataset/make_full_dataset.py --root . --out dataset_full
```

*(Lưu ý: Khi train lại cho domain camera mới, cập nhật luôn preprocessing + ngưỡng `T` theo hướng dẫn tại [v2/CHANGE.md](../v2/CHANGE.md).)*
