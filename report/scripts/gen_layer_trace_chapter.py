#!/usr/bin/env python3
"""Generate ch06b_layer_memory_trace.tex from golden_out/ and exact job_sched/conv_layer rules."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "golden_out"
OUT = ROOT / "report" / "chapters" / "ch06b_layer_memory_trace.tex"

# Load params
params = json.loads((GOLDEN / "params.json").read_text(encoding="utf-8"))
kept = params["kept"]  # [8, 16, 23, 31, 29]
pools = params["pools"]  # [True, True, False, True, False]

# Exact layer configs matching layer_cfg.v
LAYERS = {
    0: dict(name="L0", cin=1,  cout=8,  hw=64, groups=1, pool=True,  bank_in="u\\_b0/u\\_b1 (img 4b)", bank_out="u\\_b2 (ring 4 hàng)", mac_per_row=64*1*9*1),
    1: dict(name="L1", cin=8,  cout=16, hw=32, groups=2, pool=True,  bank_in="u\\_b2 (ring L0)",      bank_out="u\\_t1 (full 16x16)", mac_per_row=32*8*9*2),
    2: dict(name="L2", cin=16, cout=23, hw=16, groups=3, pool=False, bank_in="u\\_t1 (full L1)",      bank_out="u\\_b0/u\\_b1 (ring L2)", mac_per_row=16*16*9*3),
    3: dict(name="L3", cin=23, cout=31, hw=16, groups=4, pool=True,  bank_in="u\\_b0/u\\_b1 (ring L2)", bank_out="u\\_b2 (ring L3)", mac_per_row=16*23*9*4),
    4: dict(name="L4", cin=31, cout=29, hw=8,  groups=4, pool=False, bank_in="u\\_b2 (ring L3)",      bank_out="gap\\_fc (S[0..28])", mac_per_row=8*31*9*4),
}

# Exact simulation of job_sched.v
def simulate_job_sched():
    jobs = []
    q = 0
    next_l0 = 0
    pq = 0
    next_l2 = 0
    last_l4 = False
    state = "S_P1CK"
    kind = None
    job_layer = 0
    job_row = 0

    while state != "S_DONE":
        if state == "S_P1CK":
            if q == 16:
                pq = 0
                next_l2 = 0
                state = "S_P2CK"
            else:
                tgt0 = min(2 * q + 2, 31)
                if next_l0 <= tgt0:
                    job_layer, job_row, kind = 0, 2 * next_l0, "K\\_L0A"
                    state = "S_ISSUE"
                else:
                    job_layer, job_row, kind = 1, 2 * q, "K\\_L1A"
                    state = "S_ISSUE"
        elif state == "S_ISSUE":
            phase = 1 if job_layer in (0, 1) else 2
            jobs.append((phase, kind, job_layer, job_row))
            state = "S_AFTER"
        elif state == "S_AFTER":
            if kind == "K\\_L0A":
                next_l0 += 1
                job_layer, job_row, kind = 0, job_row + 1, "K\\_L0B"
                state = "S_ISSUE"
            elif kind == "K\\_L0B":
                state = "S_P1CK"
            elif kind == "K\\_L1A":
                job_layer, job_row, kind = 1, job_row + 1, "K\\_L1B"
                state = "S_ISSUE"
            elif kind == "K\\_L1B":
                q += 1
                state = "S_P1CK"
            elif kind == "K\\_L2":
                next_l2 += 1
                state = "S_P2CK"
            elif kind == "K\\_L3A":
                job_layer, job_row, kind = 3, job_row + 1, "K\\_L3B"
                state = "S_ISSUE"
            elif kind == "K\\_L3B":
                if pq != 0:
                    job_layer, job_row, kind = 4, pq - 1, "K\\_L4M"
                    state = "S_ISSUE"
                else:
                    pq += 1
                    state = "S_P2CK"
            elif kind == "K\\_L4M":
                pq += 1
                state = "S_P2CK"
            elif kind == "K\\_L4L":
                state = "S_DONE"
        elif state == "S_P2CK":
            if pq == 8:
                if not last_l4:
                    last_l4 = True
                    job_layer, job_row, kind = 4, 7, "K\\_L4L"
                    state = "S_ISSUE"
                else:
                    state = "S_DONE"
            else:
                tgt2 = min(2 * pq + 2, 15)
                if next_l2 <= tgt2:
                    job_layer, job_row, kind = 2, next_l2, "K\\_L2"
                    state = "S_ISSUE"
                else:
                    job_layer, job_row, kind = 3, 2 * pq, "K\\_L3A"
                    state = "S_ISSUE"
    return jobs

jobs = simulate_job_sched()
assert len(jobs) == 136, f"Expected 136 jobs, got {len(jobs)}"

# Verify ring buffer liveness / zero overwrite hazard
def verify_and_annotate(jobs):
    # Track which logical row currently occupies each ring slot
    ring_l0 = [None] * 4  # written by L0 pooled (row//2), read by L1 (iy in row-1..row+1)
    ring_l2 = [None] * 4  # written by L2 (row), read by L3 (iy in row-1..row+1)
    ring_l3 = [None] * 4  # written by L3 pooled (row//2), read by L4 (iy in row-1..row+1)

    # Compute last job index that reads each logical row
    last_read_l0 = {}
    last_read_l2 = {}
    last_read_l3 = {}
    for idx, (ph, kd, ly, rw) in enumerate(jobs):
        hw = LAYERS[ly]["hw"]
        r_lo = max(0, rw - 1)
        r_hi = min(hw - 1, rw + 1)
        for ry in range(r_lo, r_hi + 1):
            if ly == 1:
                last_read_l0[ry] = idx
            elif ly == 3:
                last_read_l2[ry] = idx
            elif ly == 4:
                last_read_l3[ry] = idx

    rows = []
    hazards = 0
    for idx, (ph, kd, ly, rw) in enumerate(jobs):
        hw = LAYERS[ly]["hw"]
        r_lo = max(0, rw - 1)
        r_hi = min(hw - 1, rw + 1)
        read_str = f"{r_lo}..{r_hi}"
        if ly == 0:
            slot = (rw // 2) & 3
            if rw % 2 == 0:
                prev = ring_l0[slot]
                if prev is not None and last_read_l0.get(prev, -1) >= idx:
                    hazards += 1
                ring_l0[slot] = rw // 2
            wr_str = f"b2 slot {slot} (p={rw//2})"
        elif ly == 1:
            for ry in range(r_lo, r_hi + 1):
                assert ring_l0[ry & 3] == ry, f"L1 hazard at job {idx}: need {ry}, got {ring_l0[ry&3]}"
            wr_str = f"t1 r={rw//2} ({'ch' if rw%2==0 else 'le'})"
        elif ly == 2:
            slot = rw & 3
            prev = ring_l2[slot]
            if prev is not None and last_read_l2.get(prev, -1) >= idx:
                hazards += 1
            ring_l2[slot] = rw
            wr_str = f"b0/1 slot {slot}"
        elif ly == 3:
            for ry in range(r_lo, r_hi + 1):
                assert ring_l2[ry & 3] == ry, f"L3 hazard at job {idx}: need {ry}, got {ring_l2[ry&3]}"
            slot = (rw // 2) & 3
            if rw % 2 == 0:
                prev = ring_l3[slot]
                if prev is not None and last_read_l3.get(prev, -1) >= idx:
                    hazards += 1
                ring_l3[slot] = rw // 2
            wr_str = f"b2 slot {slot} (p={rw//2})"
        else:
            for ry in range(r_lo, r_hi + 1):
                assert ring_l3[ry & 3] == ry, f"L4 hazard at job {idx}: need {ry}, got {ring_l3[ry&3]}"
            wr_str = f"S[0..28] += r{rw}"

        mac = LAYERS[ly]["mac_per_row"]
        rows.append((idx, ph, kd, ly, rw, read_str, wr_str, mac))
    assert hazards == 0, f"Detected {hazards} overwrite hazards!"
    return rows

job_rows = verify_and_annotate(jobs)
total_mac = sum(r[7] for r in job_rows)
assert total_mac == 578304, f"Expected 578304 MAC cycles, got {total_mac}"

# Load golden activations/accumulators
def load_hex_u(path):
    return [int(line.strip(), 16) for line in path.read_text().splitlines() if line.strip()]

def load_hex_s32(path):
    vals = []
    for line in path.read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        v = int(s, 16)
        if v >= 0x80000000:
            v -= 0x100000000
        vals.append(v)
    return vals

def stats_u(vals):
    n = len(vals)
    zeros = sum(1 for v in vals if v == 0)
    sat = sum(1 for v in vals if v == 63)
    return dict(n=n, vmin=min(vals), vmax=max(vals), mean=sum(vals)/n,
                zero_pct=100.0*zeros/n, sat_pct=100.0*sat/n, zeros=zeros, sat=sat)

def stats_s(vals):
    n = len(vals)
    max_abs = max(abs(v) for v in vals)
    bits = max_abs.bit_length() + 1 if max_abs > 0 else 1
    return dict(n=n, vmin=min(vals), vmax=max(vals), max_abs=max_abs, bits=bits)

img_stats = {}
for img_id in (0, 362):
    img_stats[img_id] = {"in": stats_u(load_hex_u(GOLDEN / f"img{img_id}_in.hex"))}
    for li in range(5):
        img_stats[img_id][f"acc{li}"] = stats_s(load_hex_s32(GOLDEN / f"img{img_id}_acc_L{li}.hex"))
        img_stats[img_id][f"out{li}"] = stats_u(load_hex_u(GOLDEN / f"img{img_id}_out_L{li}.hex"))
    fc = load_hex_s32(GOLDEN / f"img{img_id}_fc.hex")
    assert len(fc) == 32
    img_stats[img_id]["S"] = fc[:29]
    img_stats[img_id]["a0"] = fc[29]
    img_stats[img_id]["a1"] = fc[30]
    img_stats[img_id]["D"] = fc[31]

# Decode fc_w.hex and cross-check bit-exact
def decode_w(code):
    s = (code >> 3) & 1
    e = code & 7
    return (s, e)

def prod_w(x, code):
    s, e = decode_w(code)
    if e == 0:
        return 0
    mag = x << (7 - e)
    return -mag if s else mag

fcw = load_hex_u(GOLDEN / "fc_w.hex")
assert len(fcw) == 58
w0, w1 = fcw[:29], fcw[29:]
for img_id in (0, 362):
    S = img_stats[img_id]["S"]
    a0_calc = sum(prod_w(S[c], w0[c]) for c in range(29))
    a1_calc = sum(prod_w(S[c], w1[c]) for c in range(29))
    assert a0_calc == img_stats[img_id]["a0"], f"img{img_id} a0 mismatch: {a0_calc} vs {img_stats[img_id]['a0']}"
    assert a1_calc == img_stats[img_id]["a1"], f"img{img_id} a1 mismatch: {a1_calc} vs {img_stats[img_id]['a1']}"
    assert (a1_calc - a0_calc) == img_stats[img_id]["D"]

kept_l4 = params["kept_idx"][4]

# Emit LaTeX
lines = []
lines.append(r"\chapter[Vòng đời bộ nhớ và lịch trình 136 job]{Vòng đời Bộ nhớ, Lịch trình 136 Job và Dấu vết Tầng trên Dữ liệu Golden}")
lines.append(r"\label{ch:layer_memory_trace}")
lines.append("")
lines.append(r"Chương này liên kết trực tiếp mã điều phối \texttt{job\_sched.v}, công thức ánh xạ địa chỉ trong \texttt{conv\_layer.v} và các tệp kết quả trung gian thực tế trong thư mục \texttt{golden\_out/} (\texttt{img0} và \texttt{img362}). Ba câu hỏi kỹ thuật được chứng minh bằng số liệu cụ thể: (1) mọi slot của bộ đệm vòng (ring buffer) có thực sự an toàn trước nguy cơ ghi đè ở cả 136 job hay không, (2) biên độ thực tế của bộ tích lũy \texttt{acc} và độ thưa/bão hòa của đầu ra 6-bit trên từng tầng ra sao, và (3) từng kênh GAP trong 29 kênh L4 đóng góp bao nhiêu vào giá trị quyết định $D = a_1 - a_0$.")
lines.append("")

# Section 1: Summary of phases and 136 jobs
lines.append(r"\section{Chứng minh an toàn ghi đè qua mô phỏng toàn bộ 136 job}")
lines.append("")
lines.append(r"Trong mô phỏng Python bám sát từng trạng thái \texttt{S\_P1CK}, \texttt{S\_ISSUE}, \texttt{S\_AFTER}, \texttt{S\_P2CK} của \texttt{job\_sched.v}, bộ kiểm chứng theo dõi thời điểm đọc cuối cùng (\textit{last-read job index}) của từng hàng logic trên ba bộ đệm vòng 4 hàng: \texttt{u\_b2} (chứa hàng pooled của L0 ở Pha~1 và hàng pooled của L3 ở Pha~2), \texttt{u\_b0/u\_b1} (chứa hàng L2 ở Pha~2). Kết quả kiểm tra tự động xác nhận: \textbf{0 xung đột ghi đè (\textit{0 overwrite hazards})} và \textbf{đúng 578,304 chu kỳ MAC} trên 136 job.")
lines.append("")

# Per-layer job count summary table
lines.append(r"\begin{table}[htbp]")
lines.append(r"\centering")
lines.append(r"\caption{Phân bố 136 job và 578,304 chu kỳ MAC theo tầng và loại công việc}")
lines.append(r"\label{tab:job_summary_136}")
lines.append(r"\small")
lines.append(r"\begin{tabular}{@{}c c c r r r l@{}}")
lines.append(r"\toprule")
lines.append(r"\textbf{Pha} & \textbf{Tầng} & \textbf{Số job} & \textbf{MAC / job} & \textbf{Tổng MAC} & \textbf{Tỷ trọng} & \textbf{Bộ nhớ đọc $\to$ ghi} \\")
lines.append(r"\midrule")
for ly in range(5):
    cnt = sum(1 for r in job_rows if r[3] == ly)
    mac_j = LAYERS[ly]["mac_per_row"]
    tot = cnt * mac_j
    pct = 100.0 * tot / total_mac
    ph = 1 if ly in (0, 1) else 2
    lines.append(f"{ph} & L{ly} & {cnt} & {mac_j:,} & {tot:,} & {pct:.2f}\\% & {LAYERS[ly]['bank_in']} $\\to$ {LAYERS[ly]['bank_out']} \\\\")
lines.append(r"\midrule")
lines.append(f"--- & \\textbf{{Tổng}} & \\textbf{{136}} & --- & \\textbf{{{total_mac:,}}} & \\textbf{{100.00\\%}} & 0 hazard ghi đè \\\\")
lines.append(r"\bottomrule")
lines.append(r"\end{tabular}")
lines.append(r"\end{table}")
lines.append("")

# Full 136-job longtable
lines.append(r"Bảng~\ref{tab:full_136_jobs} liệt kê đầy đủ toàn bộ 136 job theo đúng thứ tự phần cứng phát ra, kèm khoảng hàng nguồn $i_y$ cần đọc, vị trí slot ring buffer bị ghi và số chu kỳ MAC của từng job.")
lines.append("")
lines.append(r"\begingroup\scriptsize\setlength{\tabcolsep}{4pt}")
lines.append(r"\begin{longtable}{@{}r c l c r l l r@{}}")
lines.append(r"\caption{Lịch trình chi tiết toàn bộ 136 job của \texttt{job\_sched.v} và ánh xạ bộ nhớ vòng}\label{tab:full_136_jobs}\\")
lines.append(r"\toprule")
lines.append(r"\textbf{\#} & \textbf{Pha} & \textbf{Kind} & \textbf{Tầng} & \textbf{Hàng} & \textbf{Đọc hàng $i_y$} & \textbf{Ghi đích (bank / slot)} & \textbf{MAC} \\")
lines.append(r"\midrule\endfirsthead")
lines.append(r"\toprule")
lines.append(r"\textbf{\#} & \textbf{Pha} & \textbf{Kind} & \textbf{Tầng} & \textbf{Hàng} & \textbf{Đọc hàng $i_y$} & \textbf{Ghi đích (bank / slot)} & \textbf{MAC} \\")
lines.append(r"\midrule\endhead")
lines.append(r"\bottomrule\endlastfoot")
for idx, ph, kd, ly, rw, rd_s, wr_s, mac in job_rows:
    # Subtle rule separating Phase 1 and Phase 2
    if idx == 96:
        lines.append(r"\midrule")
    lines.append(f"{idx} & {ph} & \\texttt{{{kd}}} & L{ly} & {rw} & \\texttt{{{rd_s}}} & \\texttt{{{wr_s}}} & {mac:,} \\\\")
lines.append(r"\end{longtable}")
lines.append(r"\endgroup")
lines.append("")

# Section 2: Activation and accumulator dynamic range from golden_out
lines.append(r"\section{Phân bố động của bộ tích lũy và độ thưa đầu ra trên \texttt{img0} và \texttt{img362}}")
lines.append("")
lines.append(r"Hai ảnh mẫu tiêu biểu được lưu đầy đủ trong \texttt{golden\_out/} đại diện cho hai tình huống quan trọng: \texttt{img0} (nhãn gốc 0, \textit{no\_person}, nhưng dự đoán nhầm \textit{person} với $D = 3,200$ sát ngưỡng $T = 2,688$) và \texttt{img362} (nhãn gốc 1, \textit{person}, dự đoán đúng rất tự tin với $D = 33,280$). Bảng~\ref{tab:golden_acc_range} và Bảng~\ref{tab:golden_act_sparsity} tóm tắt thống kê chính xác toàn bộ phần tử \texttt{acc} và đầu ra 6-bit \texttt{out} ở từng tầng.")
lines.append("")

lines.append(r"\begin{table}[htbp]")
lines.append(r"\centering")
lines.append(r"\caption{Khoảng giá trị thực tế và số bit có dấu cần thiết của \texttt{acc} (đọc từ \texttt{golden\_out/})}")
lines.append(r"\label{tab:golden_acc_range}")
lines.append(r"\scriptsize")
lines.append(r"\begin{tabular}{@{}c c r r r r c@{}}")
lines.append(r"\toprule")
lines.append(r"\textbf{Tầng} & \textbf{Ảnh} & \textbf{Số phần tử} & $\min(\text{acc})$ & $\max(\text{acc})$ & $\max|\text{acc}|$ & \textbf{Bit cần (RTL: 24b)} \\")
lines.append(r"\midrule")
for li in range(5):
    for img_id in (0, 362):
        st = img_stats[img_id][f"acc{li}"]
        lines.append(f"L{li} & \\texttt{{img{img_id}}} & {st['n']:,} & {st['vmin']:,} & {st['vmax']:,} & {st['max_abs']:,} & {st['bits']} b \\\\")
lines.append(r"\bottomrule")
lines.append(r"\end{tabular}")
lines.append(r"\end{table}")
lines.append("")

lines.append(r"Quan sát rất giá trị từ Bảng~\ref{tab:golden_acc_range}: biên độ lớn nhất của bộ tích lũy trên hai ảnh mẫu là $47,433$ ở tầng L4 của \texttt{img362} (cần 17 bit có dấu; trên toàn bộ 921 ảnh ở Bảng~\ref{tab:acc_range}, cực trị đạt $69,480$ = 18 bit có dấu). Do đó, việc chọn \textbf{24-bit có dấu} (\texttt{[-8,388,608, +8,388,607]}) trong \texttt{pe\_lane.v} và \texttt{pe\_array.v} tạo biên an toàn rộng 6--7 bit cho cả các ảnh cực đoan lẫn bộ test \texttt{rnd*}/\texttt{corner*} mà không làm phát sinh mạch bão hòa ở từng chu kỳ.")
lines.append("")

lines.append(r"\begin{table}[htbp]")
lines.append(r"\centering")
lines.append(r"\caption{Độ thưa ($q=0$), tỷ lệ bão hòa ($q=63$) và giá trị trung bình đầu ra 6-bit từng tầng}")
lines.append(r"\label{tab:golden_act_sparsity}")
lines.append(r"\scriptsize")
lines.append(r"\begin{tabular}{@{}c c r r r r r r@{}}")
lines.append(r"\toprule")
lines.append(r"\textbf{Tầng} & \textbf{Ảnh} & \textbf{Số phần tử} & \textbf{Min} & \textbf{Max} & \textbf{Mean} & \textbf{Tỷ lệ $q=0$} & \textbf{Tỷ lệ $q=63$} \\")
lines.append(r"\midrule")
for img_id in (0, 362):
    st = img_stats[img_id]["in"]
    lines.append(f"In (4b) & \\texttt{{img{img_id}}} & {st['n']:,} & {st['vmin']} & {st['vmax']} & {st['mean']:.2f} & {st['zero_pct']:.2f}\\% & --- \\\\")
for li in range(5):
    for img_id in (0, 362):
        st = img_stats[img_id][f"out{li}"]
        lines.append(f"L{li} (6b) & \\texttt{{img{img_id}}} & {st['n']:,} & {st['vmin']} & {st['vmax']} & {st['mean']:.2f} & {st['zero_pct']:.2f}\\% & {st['sat_pct']:.2f}\\% \\\\")
lines.append(r"\bottomrule")
lines.append(r"\end{tabular}")
lines.append(r"\end{table}")
lines.append("")

# PGFPlots chart of zero sparsity
c0_coords = " ".join(f"(L{li},{img_stats[0][f'out{li}']['zero_pct']:.2f})" for li in range(5))
c362_coords = " ".join(f"(L{li},{img_stats[362][f'out{li}']['zero_pct']:.2f})" for li in range(5))
lines.append(r"\begin{figure}[htbp]")
lines.append(r"\centering")
lines.append(r"\begin{tikzpicture}")
lines.append(r"\begin{axis}[")
lines.append(r"  ybar, width=0.88\textwidth, height=5.8cm, bar width=14pt,")
lines.append(r"  symbolic x coords={L0,L1,L2,L3,L4}, xtick=data,")
lines.append(r"  ymin=0, ymax=92, ylabel={Tỷ lệ phần tử bằng 0 (\%)},")
lines.append(r"  legend style={at={(0.5,1.03)}, anchor=south, legend columns=-1, font=\sffamily\footnotesize, draw=rulegray, fill=white},")
lines.append(r"  grid=major, grid style={dashed, rulegray!70},")
lines.append(r"  nodes near coords, every node near coord/.append style={font=\sffamily\tiny, rotate=90, anchor=west}")
lines.append(r"]")
lines.append(f"  \\addplot[fill=navy!80, draw=navy] coordinates {{{c0_coords}}};")
lines.append(f"  \\addplot[fill=teal!80, draw=teal] coordinates {{{c362_coords}}};")
lines.append(r"  \legend{{\texttt{img0} (FP, $D=3200$)},{\texttt{img362} (TP, $D=33280$)}}")
lines.append(r"\end{axis}")
lines.append(r"\end{tikzpicture}")
lines.append(r"\caption{Tỷ lệ kích hoạt bị ReLU cắt về 0 qua 5 tầng tích chập (dữ liệu thực từ \texttt{golden\_out/}).}")
lines.append(r"\label{fig:golden_sparsity}")
lines.append(r"\end{figure}")
lines.append("")

# Section 3: Full 29-channel GAP + FC decomposition
lines.append(r"\section{Phân rã đóng góp 29 kênh GAP--FC vào quyết định $D$}")
lines.append("")
lines.append(r"Bảng~\ref{tab:gap_fc_decomp} trình bày toàn bộ 29 kênh sống sót của tầng L4, mã trọng số 4-bit \texttt{fc\_w[0..28]} (lớp 0) và \texttt{fc\_w[29..57]} (lớp 1), tổng không gian $S[c]$ cùng đóng góp chính xác $\Delta_c = p_{1,c} - p_{0,c}$ vào biên độ quyết định $D = a_1 - a_0$. Các giá trị đều đã được kiểm chứng khớp tuyệt đối (\textit{bit-exact assert}) với ba từ cuối của \texttt{img0\_fc.hex} và \texttt{img362\_fc.hex}.")
lines.append("")

def fmt_w(code):
    s, e = decode_w(code)
    if e == 0:
        return "0"
    sgn = "-" if s else "+"
    return f"{sgn}$2^{{-{e}}}$"

lines.append(r"\begingroup\scriptsize\setlength{\tabcolsep}{3.5pt}")
lines.append(r"\begin{longtable}{@{}r r c c r r r r r r@{}}")
lines.append(r"\caption{Phân rã đóng góp từng kênh GAP--FC trên \texttt{img0} và \texttt{img362}}\label{tab:gap_fc_decomp}\\")
lines.append(r"\toprule")
lines.append(r"\textbf{$c$} & \textbf{Gốc} & \textbf{$w_0$} & \textbf{$w_1$} & \textbf{$S_0[c]$} & \textbf{$\Delta_0[c]$} & \textbf{$S_{362}[c]$} & \textbf{$\Delta_{362}[c]$} & \textbf{Hiệu $\Delta$} & \textbf{Vai trò} \\")
lines.append(r"\midrule\endfirsthead")
lines.append(r"\toprule")
lines.append(r"\textbf{$c$} & \textbf{Gốc} & \textbf{$w_0$} & \textbf{$w_1$} & \textbf{$S_0[c]$} & \textbf{$\Delta_0[c]$} & \textbf{$S_{362}[c]$} & \textbf{$\Delta_{362}[c]$} & \textbf{Hiệu $\Delta$} & \textbf{Vai trò} \\")
lines.append(r"\midrule\endhead")
lines.append(r"\bottomrule\endlastfoot")

sum_d0 = 0
sum_d362 = 0
for c in range(29):
    s0 = img_stats[0]["S"][c]
    s362 = img_stats[362]["S"][c]
    d0 = prod_w(s0, w1[c]) - prod_w(s0, w0[c])
    d362 = prod_w(s362, w1[c]) - prod_w(s362, w0[c])
    sum_d0 += d0
    sum_d362 += d362
    diff = d362 - d0
    role = "ủng hộ mạnh" if diff > 3000 else ("phản đối mạnh" if diff < -3000 else "cân bằng")
    lines.append(f"{c} & {kept_l4[c]} & {fmt_w(w0[c])} & {fmt_w(w1[c])} & {s0:,} & {d0:,} & {s362:,} & {d362:,} & {diff:,} & {role} \\\\")

lines.append(r"\midrule")
lines.append(f"\\multicolumn{{4}}{{l}}{{\\textbf{{Tổng cộng ($D = a_1 - a_0$)}}}} & --- & \\textbf{{{sum_d0:,}}} & --- & \\textbf{{{sum_d362:,}}} & \\textbf{{{sum_d362 - sum_d0:,}}} & $T=2,688$ \\\\")
lines.append(r"\end{longtable}")
lines.append(r"\endgroup")
lines.append("")
lines.append(r"Kiểm tra cộng tổng cho thấy: ở \texttt{img0}, $a_0 = -14{,}976$, $a_1 = -11{,}776 \Rightarrow D = 3{,}200 > 2{,}688$ (nên bộ phân loại xuất \texttt{people = 1}, dương tính giả sát ngưỡng); còn ở \texttt{img362}, $a_0 = -21{,}056$, $a_1 = 12{,}224 \Rightarrow D = 33{,}280 \gg 2{,}688$ (dương tính thật với biên độ hơn $12\times$ ngưỡng). Phân rã theo từng kênh này đặc biệt hữu ích khi gỡ lỗi sai lệch 1~LSB ở cuối pipeline \texttt{gap\_fc.v}, bởi kỹ sư chỉ cần đối chiếu mảng 29 phần tử $S[c]$ trước khi tìm đến phép dịch \texttt{prod(s\_data, fcw)}.")
lines.append("")

OUT.write_text("\n".join(lines), encoding="utf-8")
print(f"Wrote {OUT.name}: {len(lines)} lines, 136 jobs (0 hazards), MAC={total_mac}")
print(f"Verified img0: a0={img_stats[0]['a0']}, a1={img_stats[0]['a1']}, D={img_stats[0]['D']}")
print(f"Verified img362: a0={img_stats[362]['a0']}, a1={img_stats[362]['a1']}, D={img_stats[362]['D']}")
