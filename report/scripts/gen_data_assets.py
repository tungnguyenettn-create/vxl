#!/usr/bin/env python3
"""Generate exact LaTeX data files from the actual repository artifacts."""
import json
import os
import re
import glob
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PCA = os.path.join(ROOT, "person_cnn_accelarator")
OUT = os.path.join(ROOT, "report", "chapters")
DATA = os.path.join(ROOT, "report", "data")
os.makedirs(OUT, exist_ok=True)
os.makedirs(DATA, exist_ok=True)


def tex_esc(s):
    return (
        str(s)
        .replace("\\", "\\textbackslash{}")
        .replace("_", "\\_")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("#", "\\#")
        .replace("$", "\\$")
    )


def sign_ext(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def read_mem(path):
    with open(path, encoding="utf-8") as f:
        return [int(l.strip(), 16) for l in f if l.strip()]


# 1. BN parameters & FC weights
def gen_bn_fc():
    with open(os.path.join(PCA, "weight_mem", "params.json")) as f:
        p = json.load(f)
    kept = p["kept"]
    kept_idx = p["kept_idx"]
    SH = p["SH"]

    lines = []
    lines.append("% Auto-generated from person_cnn_accelarator/weight_mem/")
    for L in range(5):
        ms = [sign_ext(v, 16) for v in read_mem(os.path.join(PCA, "weight_mem", f"bn_M_L{L}.mem"))]
        bs = [sign_ext(v, 30) for v in read_mem(os.path.join(PCA, "weight_mem", f"bn_B_L{L}.mem"))]
        m_hex = read_mem(os.path.join(PCA, "weight_mem", f"bn_M_L{L}.mem"))
        b_hex = read_mem(os.path.join(PCA, "weight_mem", f"bn_B_L{L}.mem"))
        lines.append(f"\\subsection{{Tầng L{L}: {kept[L]} kênh giữ lại ($SH = {SH[L]}$)}}")
        lines.append("\\begin{longtable}{@{}r r r l r l@{}}")
        lines.append(f"\\caption{{Tham số BatchNorm gấp của tầng L{L} ($M$: 16-bit có dấu, $B_q$: 30-bit có dấu, $SH={SH[L]}$)}}\\label{{tab:bn_L{L}}}\\\\")
        lines.append("\\toprule")
        lines.append("Kênh $c$ & Kênh gốc & $M[c]$ (Dec) & $M[c]$ (Hex) & $B_q[c]$ (Dec) & $B_q[c]$ (Hex) \\\\")
        lines.append("\\midrule\\endfirsthead")
        lines.append("\\toprule")
        lines.append("Kênh $c$ & Kênh gốc & $M[c]$ (Dec) & $M[c]$ (Hex) & $B_q[c]$ (Dec) & $B_q[c]$ (Hex) \\\\")
        lines.append("\\midrule\\endhead")
        lines.append("\\bottomrule\\endlastfoot")
        for c in range(len(ms)):
            lines.append(
                f"{c} & {kept_idx[L][c]} & {ms[c]} & \\texttt{{0x{m_hex[c]:04X}}} & {bs[c]} & \\texttt{{0x{b_hex[c]:08X}}} \\\\"
            )
        lines.append("\\end{longtable}")
        lines.append("")

    # FC weights
    fc = read_mem(os.path.join(PCA, "weight_mem", "fc_w.mem"))
    n_in = kept[-1]
    def dec_pow2(code):
        s = (code >> 3) & 1
        e = code & 7
        if e == 0:
            return "0", 0
        mag = 1 << (7 - e)
        sgn = "-" if s else "+"
        return f"${sgn}2^{{-{e}}}$", (-mag if s else mag)

    lines.append("\\subsection{Trọng số lớp Fully Connected (58 mã 4-bit)}")
    lines.append("\\begin{longtable}{@{}r r c c r c c r@{}}")
    lines.append("\\caption{Toàn bộ 58 mã trọng số lớp FC (2 lớp $\\times$ 29 kênh từ GAP)}\\label{tab:fc_weights}\\\\")
    lines.append("\\toprule")
    lines.append("Kênh $c$ & Gốc & Mã $C_0$ & $w_0$ & $w_{0,\\text{int}}$ & Mã $C_1$ & $w_1$ & $w_{1,\\text{int}}$ \\\\")
    lines.append("\\midrule\\endfirsthead")
    lines.append("\\toprule")
    lines.append("Kênh $c$ & Gốc & Mã $C_0$ & $w_0$ & $w_{0,\\text{int}}$ & Mã $C_1$ & $w_1$ & $w_{1,\\text{int}}$ \\\\")
    lines.append("\\midrule\\endhead")
    lines.append("\\bottomrule\\endlastfoot")
    for c in range(n_in):
        c0 = fc[c]
        c1 = fc[n_in + c]
        s0, i0 = dec_pow2(c0)
        s1, i1 = dec_pow2(c1)
        lines.append(
            f"{c} & {kept_idx[-1][c]} & \\texttt{{0x{c0:X}}} ({c0:04b}) & {s0} & {i0} & \\texttt{{0x{c1:X}}} ({c1:04b}) & {s1} & {i1} \\\\"
        )
    lines.append("\\end{longtable}")

    with open(os.path.join(OUT, "data_bn_table.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Wrote data_bn_table.tex")


# 2. D distribution histograms from images.json
def gen_d_hist():
    with open(os.path.join(PCA, "golden_output_mem", "images.json")) as f:
        m = json.load(f)
    imgs = m["images"]
    d_person = np.array([x["D"] for x in imgs if x["kind"] == "dataset" and x.get("label") == 1])
    d_nop = np.array([x["D"] for x in imgs if x["kind"] == "dataset" and x.get("label") == 0])
    d_rnd = np.array([x["D"] for x in imgs if x["kind"] == "uniform_random"])

    edges = np.linspace(-220000, 360000, 30)  # 29 bins of 20k
    hp, _ = np.histogram(d_person, bins=edges)
    hn, _ = np.histogram(d_nop, bins=edges)
    hr, _ = np.histogram(d_rnd, bins=edges)
    centers = 0.5 * (edges[:-1] + edges[1:]) / 1000.0  # in thousands
    with open(os.path.join(DATA, "d_hist.dat"), "w") as f:
        f.write("center person no_person random\n")
        for c, a, b, r in zip(centers, hp, hn, hr):
            f.write(f"{c:.1f} {a} {b} {r}\n")

    # Near threshold table
    near = sorted(imgs, key=lambda x: abs(x["D"] - 2688))[:12]
    lines = [
        "\\begin{tabular}{@{}l l r r r r@{}}",
        "\\toprule",
        "Mẫu & Loại & Nhãn thực & Giá trị $D$ & $|D - 2688|$ & Dự đoán \\\\",
        "\\midrule",
    ]
    for x in near:
        lbl = "-" if x.get("label") is None else str(x["label"])
        kind = "Thực" if x["kind"] == "dataset" else "Ngẫu nhiên"
        lines.append(
            f"\\texttt{{{tex_esc(x['name'])}}} & {kind} & {lbl} & {x['D']:,} & {abs(x['D']-2688):,} & {x['pred']} \\\\"
        )
    lines.extend(["\\bottomrule", "\\end{tabular}"])
    with open(os.path.join(OUT, "data_near_thresh.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Wrote d_hist.dat and data_near_thresh.tex")


# 3. VPlan implemented vs planned counts
def gen_vplans():
    vfiles = sorted(glob.glob(os.path.join(PCA, "doc", "vplan", "*_vplan.md")))
    rows = []
    dat_lines = ["block impl plan"]
    for vp in vfiles:
        mod = os.path.basename(vp).replace("_vplan.md", "")
        with open(vp, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        # Count table rows marked implemented / planned in section 5
        sec5 = re.search(r"## 5\..*?(?=## 6\.|\Z)", txt, re.S)
        s5 = sec5.group(0) if sec5 else txt
        impl = len(re.findall(r"\|\s*`?implemented`?\s*\|", s5, re.I))
        plan = len(re.findall(r"\|\s*`?planned`?\s*\|", s5, re.I))
        # fallback if format differs
        if impl == 0 and plan == 0:
            impl = len(re.findall(r"\bimplemented\b", s5, re.I))
            plan = len(re.findall(r"\bplanned\b", s5, re.I))
        # Find primary TB mention
        m_cov = re.search(r"## 8\..*?(?=\Z)", txt, re.S)
        rows.append((mod, impl, plan, os.path.getsize(vp)))
        dat_lines.append(f"{mod} {impl} {plan}")

    with open(os.path.join(DATA, "vplan_counts.dat"), "w") as f:
        f.write("\n".join(dat_lines) + "\n")

    lines = [
        "\\begin{longtable}{@{}l r r r r l@{}}",
        "\\caption{Tổng hợp trạng thái ca kiểm thử trong 18 kế hoạch kiểm chứng (\\texttt{doc/vplan/})}\\label{tab:vplan_summary}\\\\",
        "\\toprule",
        "Module & Implemented & Planned & Tổng & Tỉ lệ (\\%) & Đánh giá \\\\",
        "\\midrule\\endfirsthead",
        "\\toprule",
        "Module & Implemented & Planned & Tổng & Tỉ lệ (\\%) & Đánh giá \\\\",
        "\\midrule\\endhead",
        "\\bottomrule\\endlastfoot",
    ]
    ti = tp = 0
    for mod, imp, pln, _ in rows:
        ti += imp
        tp += pln
        tot = imp + pln
        pct = (100.0 * imp / tot) if tot else 0.0
        note = "Đạt cao" if pct >= 60 else ("Trung bình" if imp > 0 else "Gián tiếp / chưa unit TB")
        if mod == "addr_gen":
            note = "Không instantiate"
        lines.append(f"\\texttt{{{tex_esc(mod)}}} & {imp} & {pln} & {tot} & {pct:.1f}\\% & {note} \\\\")
    tot_all = ti + tp
    lines.append("\\midrule")
    lines.append(f"\\textbf{{Tổng cộng (18 khối)}} & \\textbf{{{ti}}} & \\textbf{{{tp}}} & \\textbf{{{tot_all}}} & \\textbf{{{100.0*ti/tot_all:.1f}\\%}} & \\\\")
    lines.append("\\end{longtable}")
    with open(os.path.join(OUT, "data_vplan_table.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote vplan_counts.dat and data_vplan_table.tex (impl={ti}, plan={tp})")


# 4. RTL line counts + module port tables
def gen_rtl_stats():
    rtl_files = sorted(glob.glob(os.path.join(PCA, "rtl", "*.v")))
    rtl_files.append(os.path.join(PCA, "synthesis_ready", "person_cnn_top_synth.v"))
    rows = []
    total = 0
    for rf in rtl_files:
        name = os.path.basename(rf)
        with open(rf, encoding="utf-8", errors="replace") as f:
            flines = f.readlines()
        n = len(flines)
        if name != "person_cnn_top_synth.v":
            total += n
        # Extract module ports roughly
        rows.append((name, n, os.path.getsize(rf)))
    lines = [
        "\\begin{table}[htbp]",
        "\\centering",
        "\\caption{Thống kê kích thước mã nguồn RTL trong \\texttt{person\\_cnn\\_accelarator/rtl/}}\\label{tab:rtl_sizes}",
        "\\small",
        "\\begin{tabular}{@{}l r r l@{}}",
        "\\toprule",
        "Tệp Verilog & Số dòng & Dung lượng (B) & Nhóm chức năng \\\\",
        "\\midrule",
    ]
    role = {
        "person_cnn_top.v": "Tích hợp top-level \\& FSM chính",
        "person_cnn_top_synth.v": "Vỏ tổng hợp 10 chân I/O (ngoài \\texttt{rtl/})",
        "conv_layer.v": "Động cơ tích chập theo hàng \\& requant",
        "pe_array.v": "Mảng 8 PE lane song song",
        "pe_lane.v": "Lane tính toán dịch bit power-of-2",
        "requant.v": "Nhân BN 16b, cộng $B_q$, kẹp 6-bit",
        "pool_unit.v": "Bộ so sánh Max Pooling $2\\times 2$",
        "requant_pool_top.v": "Wrapper kiểm thử mức 2",
        "job_sched.v": "Lập lịch fuse 136 job hai pha",
        "layer_cfg.v": "Bảng hằng số cấu hình 5 tầng",
        "gap_fc.v": "Cộng dồn GAP, FC shift-add \\& ngưỡng",
        "rx_buffer.v": "Đệm nhận stream RMW + cache 1 từ",
        "spi_collector_oversample.v": "SPI RX oversampling + CRC-4 + header",
        "spi_result_sender.v": "SPI TX readback 48-bit + CRC-8",
        "mem_bank6.v": "Ngân hàng RAM M9K $1024\\times 9$",
        "mem_t1.v": "RAM kích hoạt M9K $4096\\times 6$",
        "weight_rom.v": "ROM trọng số M9K tách $2048+512\\times 32$",
        "bn_rom.v": "Bảng tham số BN (ép \\texttt{logic})",
        "addr_gen.v": "Tạo địa chỉ 3x3 (không instantiate)",
    }
    for name, n, sz in rows:
        lines.append(f"\\texttt{{{tex_esc(name)}}} & {n} & {sz:,} & {role.get(name, '')} \\\\")
    lines.append("\\midrule")
    lines.append(f"\\textbf{{Tổng (18 tệp \\texttt{{rtl/}})}} & \\textbf{{{total:,}}} & & \\\\")
    lines.extend(["\\bottomrule", "\\end{tabular}", "\\end{table}"])
    with open(os.path.join(OUT, "data_rtl_sizes.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote data_rtl_sizes.tex (total {total} lines)")


# 5. Extract exact per-entity utilization from Quartus Dec 13 fit.rpt
def gen_entity_util():
    fit_path = os.path.join(PCA, "synthesis_ready", "person_cnn.fit.rpt")
    pow_path = os.path.join(PCA, "synth", "person_cnn_top", "power.rpt")

    # Parse power by hierarchy from Dec 12 power.rpt
    pow_map = {}
    with open(pow_path, encoding="latin-1", errors="replace") as f:
        plines = f.readlines()
    for i, l in enumerate(plines):
        if "Thermal Power Dissipation by Hierarchy" in l and i > 60:
            for row in plines[i+4:]:
                if not row.startswith(";"):
                    continue
                if "Value in parentheses" in row:
                    break
                cols = [c.strip() for c in row.strip(";\n").split(";")]
                if len(cols) >= 5 and "|" in cols[0]:
                    key = cols[0].strip("|").strip().split("|")[-1].strip()
                    pow_map[key] = cols[1]
            break

    with open(fit_path, encoding="latin-1", errors="replace") as f:
        flines = f.readlines()

    entities = []
    for i, l in enumerate(flines):
        if "Fitter Resource Utilization by Entity" in l and i > 60:
            for row in flines[i+4:]:
                if row.startswith("+--"):
                    break
                if not row.startswith(";"):
                    continue
                cols = [c.strip() for c in row.strip(";\n").split(";")]
                if len(cols) >= 10:
                    name = cols[0]
                    if any(x in name for x in ("multcore", "mult_66t", "mult_46t", "altsyncram:", "lpm_mult:")):
                        continue
                    if "auto_generated" in name:
                        continue
                    entities.append((name, cols[1], cols[2], cols[4], cols[5], cols[6]))
            break

    lines = [
        "\\begin{longtable}{@{}l r r r r r l@{}}",
        "\\caption{Phân bổ tài nguyên theo thực thể con (Quartus Dec 13, \\texttt{person\\_cnn.fit.rpt}) và công suất tham chiếu (Dec 12, \\texttt{power.rpt})}\\label{tab:entity_util}\\\\",
        "\\toprule",
        "Thực thể (Entity) & Logic Cells & Regs & Mem (bits) & M9K & DSP9 & Công suất* \\\\",
        "\\midrule\\endfirsthead",
        "\\toprule",
        "Thực thể (Entity) & Logic Cells & Regs & Mem (bits) & M9K & DSP9 & Công suất* \\\\",
        "\\midrule\\endhead",
        "\\bottomrule\\endlastfoot",
    ]
    for name, lc, reg, mem, m9k, dsp in entities:
        depth = len(name) - len(name.lstrip())
        clean = name.strip().strip("|")
        short = clean.split("|")[-1].strip()
        indent = "\\quad " * (depth // 3)
        pw = pow_map.get(short, "--")
        lines.append(
            f"{indent}\\texttt{{{tex_esc(short)}}} & {tex_esc(lc)} & {tex_esc(reg)} & {mem} & {m9k} & {dsp} & {tex_esc(pw)} \\\\"
        )
    lines.append("\\end{longtable}")
    lines.append("{\\footnotesize *Giá trị công suất lấy từ \\texttt{synth/person\\_cnn\\_top/power.rpt} (bản biên dịch 12/12/2026, tổng nhiệt 92.41 mW, vectorless default toggle rate). Định dạng \\texttt{tổng (riêng)}.}")
    with open(os.path.join(OUT, "data_entity_util.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote data_entity_util.tex ({len(entities)} rows)")


if __name__ == "__main__":
    gen_bn_fc()
    gen_d_hist()
    gen_vplans()
    gen_rtl_stats()
    gen_entity_util()
