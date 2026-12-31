# PersonCNN RTL Export Summary (`runs/new_run`)

## 1. Comparison vs current RTL

| Parameter | Old RTL (`iter_p2w4a6_in4`) | New Run (`runs/new_run`) | RTL action |
|---|---|---|---|
| `arch` | `8p-16p-24-32p-32` | `8p-16p-24-32p-32` | Unchanged |
| `pools` | `[1, 1, 0, 1, 0]` | `[1, 1, 0, 1, 0]` | Unchanged |
| `kept` | `[8, 16, 23, 31, 29]` | `[8, 16, 24, 29, 29]` | Update `layer_cfg.v`, `conv_layer.v` (`23->24`, `31->29`). L4 is still `29`, so `gap_fc.v` `N=29` is unchanged. |
| `SH` (`weight_mem/`) | `[19, 21, 22, 22, 23]` | `[19, 21, 22, 23, 22]` | Update shift mux in `conv_layer.v` (L2 set `23->22` so `Bq` fits 30-bit signed). |
| `SH` (`weight_mem_orig_bq31/`) | — | `[19, 21, 23, 23, 22]` | Alternative if widening `Bq` from 30b to 31b signed. |
| `T` (at tuned `thr=+0.056238`) | `2688` | `12912` | Update `localparam T` in `gap_fc.v` + `HW_T` in `golden_model_mem.py` + TB expected. |
| `T` (at `thr=0.0`) | — | `11234` | Note: on `val`, `acc@thr0 = 0.7627` vs `acc@tuned = 0.7611`. |
| `rom_map.json` `words` | `2529` | `2493` (`lo=2048`, `hi=445`) | Fits inside `2048 + 512` split ROM. Update depth check if hardcoded. |
| `bases` / `groups` | — | `[0, 9, 153, 585, 1449]` / `[1, 2, 3, 4, 4]` | Matches `pack_rom.py` (`cross-check w_all_merged: OK`). |

## 2. Important `Bq` note (Layer 2)

Default `golden_model_mem.py` chose `SH[2]=23`, giving `|Bq|max = 564,017,379` (exceeds 30-bit signed limit `2^29 = 536,870,912`).

- **`weight_mem/` (recommended):** lowers `SH[2]` from `23` to `22` (`|Bq|max = 282,008,690`, fits 30-bit signed). Verified on 1024 `val` images: `pred match = 1.0`, `acc@T = 0.7617` (identical), `auc = 0.8420` vs `0.8421`.
- **`weight_mem_orig_bq31/`:** unmodified max `SH` per layer (`[19, 21, 23, 23, 22]`); requires 31-bit signed `Bq`.

`w_L*.mem` and `rom_packed/*.mem` are identical for both variants.

## 3. Metrics (`val`, 40,688 images)

- Float `ep 100/100`: `loss 0.3739`, `val_acc 0.7797`, `auc 0.8607`, `rec@5%FPR 0.543`
- Final quantized+pruned (`model.pt`): `acc 0.7627`, `acc@thr 0.7611`, `auc 0.8434`, `rec@5%FPR 0.491`, `rec@1%FPR 0.276`
- Confusion @ `thr=0.0`: TN=`17619`, FP=`3039`, FN=`6618`, TP=`13412` (precision `0.8153`, recall `0.6696`, spec `0.8529`, F1 `0.7353`)
- Confusion @ `thr=+0.0562`: TN=`17791`, FP=`2867`, FN=`6852`, TP=`13178` (precision `0.8213`, recall `0.6579`, spec `0.8612`, F1 `0.7306`)

## 4. Contents

- `model.pt` — final quantized+pruned checkpoint
- `eval.json`, `eval_scores.npy`, `eval_labels.npy` — val evaluation
- `train.log` — full training/pruning/eval log
- `weight_mem/` — `params.json`, `w_L0..4.mem`, `bn_M_L0..4.mem`, `bn_B_L0..4.mem`, `fc_w.mem`, `w_all_merged.mem` (30-bit `Bq` compatible)
- `weight_mem_orig_bq31/` — alternate export with `SH[2]=23` (31-bit `Bq`)
- `rom_packed/` — `w_packed.mem`, `w_packed_lo.mem`, `w_packed_hi.mem`, `rom_map.json`
- `SUMMARY.md` — this file
