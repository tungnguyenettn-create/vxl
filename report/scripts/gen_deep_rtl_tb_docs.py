#!/usr/bin/env python3
"""Generate deep, meaningful, appendix-free chapters directly from repo artifacts:
  1. ch02b_params_numerics.tex     - Folded BN & FC parameter distribution analysis + tables
  2. ch08d_rtl_protocols_timing.tex - Complete protocol, reset, timing & usage constraints from doc/*.md
  3. ch09c_tb_scenarios_detail.tex  - Complete per-testbench architecture, checks & debug handbook
"""
import glob
import json
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PCA = os.path.join(ROOT, "person_cnn_accelarator")
OUT = os.path.join(ROOT, "report", "chapters")
DATA = os.path.join(ROOT, "report", "data")


def tex_esc(s):
    s = str(s)
    s = s.replace("`", "")
    for a, b in [
        ("\\", "\\textbackslash{}"),
        ("&", "\\&"),
        ("%", "\\%"),
        ("#", "\\#"),
        ("$", "\\$"),
        ("_", "\\_"),
        ("{", "\\{"),
        ("}", "\\}"),
        ("~", "\\textasciitilde{}"),
        ("^", "\\textasciicircum{}"),
    ]:
        s = s.replace(a, b)
    s = (s.replace("→", "$\\to$")
          .replace("↔", "$\\leftrightarrow$")
          .replace("×", "$\\times$")
          .replace("≤", "$\\le$")
          .replace("≥", "$\\ge$")
          .replace("≠", "$\\neq$")
          .replace("±", "$\\pm$")
          .replace("µ", "$\\mu$")
          .replace("—", "---")
          .replace("–", "--")
          .replace("∈", "$\\in$")
          .replace("…", "...")
          .replace("·", "$\\cdot$"))
    return s


def sign_ext(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def read_mem(path):
    with open(path, encoding="utf-8") as f:
        return [int(l.strip(), 16) for l in f if l.strip()]


# ------------------------------------------------------------------
# 1. ch02b_params_numerics.tex
# ------------------------------------------------------------------
def gen_ch02b():
    with open(os.path.join(PCA, "weight_mem", "params.json")) as f:
        p = json.load(f)
    kept = p["kept"]
    kept_idx = p["kept_idx"]
    SH = p["SH"]

    out = [
        "\\chapter{Đặc tả Số học và Phân bố Tham số Trọng số -- BatchNorm}",
        "\\label{ch:params_numerics}",
        "",
        "Để hiểu rõ vì sao bộ nhớ \\texttt{bn\\_rom.v} phải giữ đủ 16-bit có dấu cho $M$ và 30-bit có dấu cho $B_q$, cũng như vì sao các mã trọng số FC có thể ép gọn vào logic mà không tốn M9K, chương này phân tích trực tiếp phân bố của toàn bộ \\textbf{107 cặp tham số BatchNorm gấp} và \\textbf{58 mã trọng số FC} nạp từ \\texttt{weight\_mem/}.",
        "",
        "\\section{Phân bố độ rộng bit và ý nghĩa của số hạng làm tròn $2^{SH-1}$}",
        "Trong công thức $q = \\operatorname{clamp}((\\text{acc}\\cdot M_c + B_{q,c}) \\gg SH_i, 0, 63)$, phần bias $B_{q,c}$ luôn được cộng sẵn hằng số làm tròn gần nhất $+2^{SH_i - 1}$ ngay lúc xuất golden model. Bảng~\\ref{tab:bn_round_offset} đối chiếu trực tiếp giá trị dịch, hằng số làm tròn và biên độ thực tế của từng tầng.",
        "",
        "\\begin{table}[htbp]",
        "\\centering",
        "\\caption{So sánh hằng số làm tròn $2^{SH-1}$ và thống kê biên độ $(M, B_q)$ từng tầng}",
        "\\label{tab:bn_round_offset}",
        "\\small",
        "\\begin{tabular}{@{}c c r r r r r@{}}",
        "\\toprule",
        "\\textbf{Tầng} & $SH$ & $2^{SH-1}$ & $\\text{Mean}(M)$ & $\\max(M)$ & $\\min(B_q)$ & $\\max(B_q)$ \\\\",
        "\\midrule",
    ]
    for L in range(5):
        ms = [sign_ext(v, 16) for v in read_mem(os.path.join(PCA, "weight_mem", f"bn_M_L{L}.mem"))]
        bs = [sign_ext(v, 30) for v in read_mem(os.path.join(PCA, "weight_mem", f"bn_B_L{L}.mem"))]
        rnd = 1 << (SH[L] - 1)
        out.append(f"L{L} & {SH[L]} & {rnd:,} & {sum(ms)/len(ms):,.1f} & {max(ms):,} & {min(bs):,} & {max(bs):,} \\\\")
    out.extend([
        "\\bottomrule",
        "\\end{tabular}",
        "\\end{table}",
        "",
        "\\begin{figure}[htbp]",
        "\\centering",
        "\\begin{tikzpicture}",
        "\\begin{axis}[",
        "  ybar, width=0.9\\textwidth, height=5.5cm,",
        "  bar width=16pt,",
        "  symbolic x coords={L0,L1,L2,L3,L4},",
        "  xtick=data,",
        "  ymin=0, ymax=35000,",
        "  ylabel={Giá trị hệ số nhân $M$ (16-bit có dấu)},",
        "  legend pos=north west,",
        "  legend style={font=\\sffamily\\footnotesize, draw=rulegray, fill=white},",
        "  grid=major, grid style={dashed, rulegray!70},",
        "  title={Khoảng biến thiên $\\min / \\text{mean} / \\max$ của hệ số $M$ qua 5 tầng}",
        "]",
    ])
    mins, means, maxs = [], [], []
    for L in range(5):
        ms = [sign_ext(v, 16) for v in read_mem(os.path.join(PCA, "weight_mem", f"bn_M_L{L}.mem"))]
        mins.append(f"(L{L},{min(ms)})")
        means.append(f"(L{L},{sum(ms)/len(ms):.0f})")
        maxs.append(f"(L{L},{max(ms)})")
    out.append(f"  \\addplot[fill=navy!55, draw=navy] coordinates {{{' '.join(mins)}}}; \\addlegendentry{{Min $M$}}")
    out.append(f"  \\addplot[fill=teal!75, draw=teal!90!black] coordinates {{{' '.join(means)}}}; \\addlegendentry{{Mean $M$}}")
    out.append(f"  \\addplot[fill=amber!75, draw=amber!90!black] coordinates {{{' '.join(maxs)}}}; \\addlegendentry{{Max $M$}}")
    out.append("  \\draw[crimson, dashed, line width=0.9pt] (axis cs:L0,32767) -- (axis cs:L4,32767) node[above left, font=\\sffamily\\tiny\\bfseries, color=crimson] {Giới hạn 16-bit signed: 32,767};")
    out.extend([
        "\\end{axis}",
        "\\end{tikzpicture}",
        "\\caption{Hệ số $M$ tận dụng tối ưu dải 16-bit có dấu (đỉnh ở L3 là 30,203 = 92.2\\% trần 32,767), nhờ thuật toán tự động chọn $SH_i$ lớn nhất cho từng tầng.}",
        "\\label{fig:bn_m_range}",
        "\\end{figure}",
        "",
        "\\section{Phân bố mã trọng số Power-of-2 trên 5 tầng tích chập}",
        "Kiểm kê trực tiếp 19,044 mã trọng số tích chập trong \\texttt{weight\_mem/w\_L0..L4.mem} cho thấy mức độ thưa (tỷ lệ trọng số bằng 0) và phân bố số mũ $e$ thực tế (Bảng~\\ref{tab:w_code_dist}). Nhờ sử dụng bảng phân bố này, kỹ sư phần cứng có thể đánh giá tiềm năng nén mã hoặc cắt tỉa sâu hơn trong các phiên bản tương lai.",
        "",
        "\\begin{table}[htbp]",
        "\\centering",
        "\\caption{Phân bố số mũ $e$ của trọng số Power-of-2 trên 5 tầng tích chập và lớp FC}",
        "\\label{tab:w_code_dist}",
        "\\scriptsize",
        "\\begin{tabular}{@{}l r r r r r r r r r@{}}",
        "\\toprule",
        "\\textbf{Tầng} & \\textbf{Tổng mã} & $e=0$ (0) & $e=1$ & $e=2$ & $e=3$ & $e=4$ & $e=5$ & $e=6$ & $e=7$ \\\\",
        "\\midrule",
    ])
    for name, fn in [(f"L{i}", f"w_L{i}.mem") for i in range(5)] + [("FC", "fc_w.mem")]:
        ws = read_mem(os.path.join(PCA, "weight_mem", fn))
        cnt = [0] * 8
        for w in ws:
            cnt[w & 7] += 1
        row = f"{name} & {len(ws):,} & " + " & ".join(f"{c}" for c in cnt) + " \\\\"
        out.append(row)
    out.extend([
        "\\bottomrule",
        "\\end{tabular}",
        "\\end{table}",
        "",
        "\\section{Bảng tra cứu đầy đủ 107 tham số BatchNorm và 58 trọng số FC}",
        "Để phục vụ kiểm toán bit-exact và đối chiếu trực tiếp với \\texttt{tb\_requant\_pool} hay \\texttt{bn\_rom.v} mà không cần mở tệp hex rời, Bảng~\\ref{tab:bn_L0}--\\ref{tab:fc_weights} trình bày toàn bộ giá trị đã nạp vào phần cứng.",
        "",
        "\\input{chapters/data_bn_table}",
        "",
    ])
    with open(os.path.join(OUT, "ch02b_params_numerics.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print("Wrote ch02b_params_numerics.tex")


# ------------------------------------------------------------------
# 2. ch08d_rtl_protocols_timing.tex (from doc/*.md, NO raw code dumps!)
# ------------------------------------------------------------------
def md_to_latex_prose(md_text):
    """Convert concise Markdown paragraphs, bullets and tables (no code fences!) to LaTeX."""
    lines_out = []
    in_code = False
    in_ul = False
    in_tbl = False
    tbl_rows = []

    def flush_ul():
        nonlocal in_ul
        if in_ul:
            lines_out.append("\\end{itemize}")
            in_ul = False

    def flush_tbl():
        nonlocal in_tbl, tbl_rows
        if not in_tbl or not tbl_rows:
            in_tbl = False
            tbl_rows = []
            return
        ncols = max(len(r) for r in tbl_rows)
        if ncols < 2:
            in_tbl = False
            tbl_rows = []
            return
        colspec = " ".join(["l"] * min(ncols, 2) + ["X"] * max(0, ncols - 2))
        if ncols >= 5:
            colspec = " ".join(["l"] * ncols)
            lines_out.append("\\begin{center}\\tiny\\begin{tabular}{@{}" + colspec + "@{}}\\toprule")
        else:
            lines_out.append("\\begin{center}\\scriptsize\\begin{tabularx}{\\textwidth}{@{}" + colspec + "@{}}\\toprule")
        for idx, r in enumerate(tbl_rows):
            padded = r + [""] * (ncols - len(r))
            cells = [tex_esc(c) for c in padded[:ncols]]
            if idx == 0:
                lines_out.append(" & ".join(f"\\textbf{{{c}}}" for c in cells) + " \\\\ \\midrule")
            else:
                lines_out.append(" & ".join(cells) + " \\\\")
        if ncols >= 5:
            lines_out.append("\\bottomrule\\end{tabular}\\end{center}")
        else:
            lines_out.append("\\bottomrule\\end{tabularx}\\end{center}")
        in_tbl = False
        tbl_rows = []

    for raw in md_text.splitlines():
        s = raw.strip()
        if s.startswith("```"):
            flush_ul()
            flush_tbl()
            in_code = not in_code
            continue
        if in_code:
            continue
        if s.startswith("|"):
            flush_ul()
            if re.match(r"^\|\s*[-:]+", s):
                continue
            in_tbl = True
            tbl_rows.append([c.strip() for c in s.strip("|").split("|")])
            continue
        else:
            flush_tbl()
        if not s:
            flush_ul()
            lines_out.append("")
            continue
        if s.startswith(("- ", "* ")):
            if not in_ul:
                lines_out.append("\\begin{itemize}\\small")
                in_ul = True
            item = s[2:].strip()
            # handle bold **...**
            item = re.sub(r"\*\*(.+?)\*\*", lambda m: "\\textbf{" + tex_esc(m.group(1)) + "}", item)
            # avoid double escaping already wrapped \textbf
            if "\\textbf{" not in item:
                item = tex_esc(item)
            else:
                parts = re.split(r"(\\textbf\{.*?\})", item)
                item = "".join(pt if pt.startswith("\\textbf{") else tex_esc(pt) for pt in parts)
            lines_out.append(f"  \\item {item}")
        else:
            flush_ul()
            if s.startswith("#"):
                continue
            # Clean bold/italic safely
            para = re.sub(r"\*\*(.+?)\*\*", lambda m: "BOLDSTART" + m.group(1) + "BOLDEND", s)
            para = tex_esc(para)
            para = para.replace("BOLDSTART", "\\textbf{").replace("BOLDEND", "}")
            lines_out.append(para)

    flush_ul()
    flush_tbl()
    return "\n".join(lines_out)


def gen_ch08d():
    order = [
        "person_cnn_top",
        "conv_layer",
        "pe_array",
        "pe_lane",
        "requant",
        "pool_unit",
        "requant_pool_top",
        "job_sched",
        "gap_fc",
        "layer_cfg",
        "mem_bank6",
        "mem_t1",
        "weight_rom",
        "bn_rom",
        "rx_buffer",
        "spi_collector_oversample",
        "spi_result_sender",
        "addr_gen",
    ]
    out = [
        "\\chapter{Hồ sơ Giao thức, Reset, Định thời và Ràng buộc Sử dụng 18 Khối RTL}",
        "\\label{ch:rtl_protocols}",
        "",
        "Chương này tổng hợp có cấu trúc toàn bộ thông số giao thức giao tiếp (\\textit{Interface Protocol}), hành vi reset (\\textit{Reset Behavior}), đặc tính định thời (\\textit{Timing Characteristics}), mô tả chức năng (\\textit{Functional Description}) và ràng buộc sử dụng (\\textit{Usage Constraints}) của cả 18 module RTL trích xuất từ bộ tài liệu kỹ thuật gốc \\texttt{person\_cnn\_accelarator/doc/*.md}. Nội dung được trình bày hoàn toàn dưới dạng đặc tả kỹ thuật (bảng, danh sách và phân tích), không chép nguyên văn mã nguồn Verilog.",
        "",
    ]
    keep_secs = [
        (4, "Giao thức giao tiếp (Interface Protocol)"),
        (5, "Hành vi Reset"),
        (6, "Đặc tính định thời (Timing Characteristics)"),
        (7, "Mô tả chức năng chi tiết"),
        (10, "Ràng buộc sử dụng (Usage Constraints)"),
    ]
    for mod in order:
        p = os.path.join(PCA, "doc", f"{mod}.md")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        out.append(f"\\section{{Đặc tả vận hành: \\texttt{{{tex_esc(mod)}}}}}")
        out.append(f"\\label{{sec:proto_{mod}}}")
        for num, title in keep_secs:
            m = re.search(rf"##\s+{num}\.\s*.*?\n(.*?)(?=\n##\s+\d+\.|\Z)", txt, re.S)
            if not m:
                continue
            body = m.group(1).strip()
            if not body or body.lower() == "none.":
                continue
            converted = md_to_latex_prose(body)
            if converted.strip():
                out.append(f"\\subsection{{{title}}}")
                out.append(converted)
        out.append("")

    with open(os.path.join(OUT, "ch08d_rtl_protocols_timing.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote ch08d_rtl_protocols_timing.tex ({len(order)} modules)")


# ------------------------------------------------------------------
# 3. ch09c_tb_scenarios_detail.tex
# ------------------------------------------------------------------
def gen_ch09c():
    out = [
        "\\chapter{Sổ tay Chi tiết Từng Testbench: Đầu vào, Tham chiếu, Kiểm tra và Gỡ lỗi}",
        "\\label{ch:tb_handbook}",
        "",
        "Chương~\ref{ch:tb_deep_dive} đã phân tích kiến trúc tổng thể và bảng các ca kiểm thử của hệ sinh thái testbench. Chương này đóng vai trò \\textbf{sổ tay vận hành chi tiết} cho từng tệp testbench thực tế trong kho mã nguồn \\texttt{person\_cnn\_accelarator/tb/} --- liệt kê rõ DUT mục tiêu, các tệp dữ liệu golden nạp vào, cơ chế khởi động, lệnh chạy nhanh (Verilator và Icarus Verilog), điều kiện báo lỗi/thoát và hướng dẫn mở waveform khi gỡ lỗi.",
        "",
    ]

    entries = [
        ("tb/tb\\_pe\\_lane.cpp \\& tb/sv/tb\\_pe\\_lane.sv", "pe\\_lane (Mức 1)",
         "Không đọc tệp ngoài; tự sinh 100,000 bộ ba ngẫu nhiên (\\texttt{code, x, acc\\_in}).",
         "So khớp trực tiếp \\texttt{acc\\_out} (24-bit có dấu) với mô hình bit-accurate \\texttt{ref\\_lane()} mô phỏng đủ \\texttt{e==0}, dịch \\texttt{7-e}, đảo dấu và quay vòng modulo $2^{24}$.",
         "In tối đa 10 dòng lỗi đầu tiên dạng \\texttt{PE MISMATCH code=... x=... acc=... exp=... got=...}; kết thúc \\texttt{tb\\_pe\\_lane: 100000 vectors, 0 fails}.",
         "Verilator: 0.03 s (C++/SV); iverilog: 1.4 s. Lệnh sóng: \\texttt{make -C tb/sv vlwave-tb\\_pe\\_lane}."),
        ("tb/tb\\_requant\\_pool.cpp \\& tb/sv/tb\\_requant\\_pool.sv", "requant\\_pool\\_top (Mức 2)",
         "Đọc \\texttt{golden\\_output\\_mem/img0000\\_acc\\_L0..4.mem}, \\texttt{img0000\\_out\\_L0..4.mem}, \\texttt{weight\\_mem/bn\\_M\\_L0..4.mem} và \\texttt{bn\\_B\\_L0..4.mem}.",
         "Kiểm tra hai tầng: (1) từng phần tử qua \\texttt{requant} đối chiếu hàm tham chiếu 41-bit có dấu (kể cả dấu âm, tràn dương $\\ge SH+6$, dịch thô/mịn); (2) gom cửa sổ $2\\times 2$ cho các tầng có pool (L0, L1, L3) qua \\texttt{pool\\_unit} và đối chiếu \\texttt{out\\_L*}.",
         "Báo \\texttt{REQUANT MISMATCH L... idx=...} hoặc \\texttt{POOL/OUT MISMATCH L... idx=...} (giới hạn 10 lỗi đầu).",
         "Verilator: 0.05 s; iverilog: 1.1 s. Lệnh: \\texttt{./scripts/run\\_sim.sh run requant}."),
        ("tb/tb\\_rx\\_proto.cpp \\& tb/sv/tb\\_rx\\_proto.sv", "rx\\_buffer (Mức 0)",
         "Tự tạo mảng 4,096 pixel giả lập và mô hình bộ nhớ 2 bank (\\texttt{u\\_b0/u\\_b1}) có trễ đọc 1 chu kỳ (\\texttt{model\\_step()}).",
         "Chạy tuần tự 7 kịch bản \\texttt{RX1..RX7}: raster liên tục, raster có khoảng trống \\texttt{pixel\\_valid=0}, hoán vị ngẫu nhiên toàn bộ 4,096 vị trí, \\texttt{input\\_first} restart giữa chừng, \\texttt{input\\_last} không kèm \\texttt{pixel\\_valid}, 2 khung nối tiếp (back-to-back), và reset giữa chừng.",
         "Sau mỗi kịch bản, \\texttt{check\\_mem()} giải nén từng nibble từ 2,048 từ nhớ và đối chiếu từng vị trí trong 4,096 pixel.",
         "Verilator: 0.05 s; iverilog: 1.1 s. Lệnh sóng: \\texttt{make -C tb/sv run-tb\\_rx\\_proto ARGS=\"+WAVE=1\"}."),
        ("tb/tb\\_proto\\_top.cpp \\& tb/sv/tb\\_proto\\_top.sv", "person\\_cnn\\_top (Mức 0b)",
         "Nạp 2 ảnh golden khác nhau từ \\texttt{golden\\_output\\_mem/} qua giao thức SPI single-CS (header \\texttt{0xA5} + 4,096 gói 32-bit CRC-4).",
         "Khung A chạy bình thường rồi đọc xả 48-bit. Khung B đợi \\texttt{busy=1} thì bơm một loạt gói SPI giả vào đường MOSI để xác nhận lớp bảo vệ \\texttt{rx\_cs=1} trong \\texttt{T\_RUN} chặn sạch nhiễu, kiểm tra \\texttt{busy} hạ đúng lúc và \\texttt{people} khớp.",
         "Kiểm tra \\texttt{busy==0} sau reset, sau Frame A, sau Frame B; đối chiếu $D$ của cả hai khung và \\texttt{people}.",
         "Verilator: 6.5 s; iverilog: 270 s. Lệnh: \\texttt{./scripts/run\\_sim.sh run proto}."),
        ("tb/tb\\_layer.cpp \\& tb/sv/tb\\_layer.sv", "person\\_cnn\\_top (Mức 3)",
         "Tham số \\texttt{+IMG=<name>} (mặc định \\texttt{img0000}) và \\texttt{+LAYER=0..4}; nạp \\texttt{acc\\_L*.mem}, \\texttt{out\\_L*.mem} và \\texttt{fc.mem}.",
         "Dùng \\texttt{tb\\_runner} đặt mặt nạ \\texttt{layer\\_mask = 1 << L} (hoặc \\texttt{0x1F} nếu chạy mọi tầng). Mỗi chu kỳ kiểm tra \\texttt{dbg\\_acc\\_v} (8 lane) và \\texttt{dbg\\_q\\_v} đối chiếu golden, đánh dấu bitmap \\texttt{seen}.",
         "Kết thúc in \\texttt{tb\\_layer <img/> mask=0x...: cycles=... fails=0 coverage\\_ok=1}. Nếu thiếu hoặc lặp bất kỳ phần tử nào thì \\texttt{coverage\\_ok=0}.",
         "Verilator: 2.4 s/ảnh; iverilog: 107--120 s/ảnh. Rất lý tưởng để xuất VCD cục bộ cho 1 tầng."),
        ("tb/tb\\_phase1.cpp \\& tb/sv/tb\\_phase1.sv", "person\\_cnn\\_top (Mức 3b --- Pha 1)",
         "Tương tự \\texttt{tb\\_layer} nhưng cố định \\texttt{layer\\_mask = 0x03} (chỉ kiểm tra L0 và L1).",
         "Tập trung phát hiện lỗi ranh giới giữa L0 và L1 trên ring buffer 4 hàng \\texttt{u\\_b2} và ghi kết quả pooled vào \\texttt{mem\\_t1} (\\texttt{u\\_t1}).",
         "Yêu cầu \\texttt{fails=0} và \\texttt{coverage\\_ok=1} trên toàn bộ tap L0/L1.",
         "Verilator: $\\sim$2.4 s/ảnh. Lệnh: \\texttt{./scripts/run\\_sim.sh run phase1 +IMG=img0000}."),
        ("tb/tb\\_phase2.cpp \\& tb/sv/tb\\_phase2.sv", "person\\_cnn\\_top (Mức 3b --- Pha 2)",
         "Cố định \\texttt{layer\\_mask = 0x1C} (chỉ kiểm tra L2, L3 và L4).",
         "Tập trung xác thực việc tái sử dụng \\texttt{u\\_b0/u\\_b1} làm ring L2, \\texttt{u\\_b2} làm ring L3, thứ tự xen kẽ \\texttt{K\\_L4M/K\\_L4L} và mảng cộng dồn \\texttt{S[0:28]}.",
         "Yêu cầu \\texttt{fails=0} và \\texttt{coverage\\_ok=1} trên toàn bộ tap L2/L3/L4.",
         "Verilator: $\\sim$2.4 s/ảnh. Lệnh: \\texttt{./scripts/run\\_sim.sh run phase2 +IMG=img0000}."),
        ("tb/tb\\_top.cpp \\& tb/sv/tb\\_top.sv", "person\\_cnn\\_top (Mức 4)",
         "Tham số \\texttt{+IMG=<name>}; bật toàn bộ mặt nạ 5 tầng (\\texttt{0x1F}) kèm \\texttt{fc.mem}.",
         "Kiểm tra trọn gói đầu cuối qua giao thức SPI: mọi tap \\texttt{acc/out} của 5 tầng, \\texttt{S[0..28]}, \\texttt{acc\\_fc0/1}, \\texttt{D}, \\texttt{people}, bitmap \\texttt{seen} đủ 100\\%, VÀ ràng buộc hiệu năng \\texttt{cycles < 800,000}.",
         "In \\texttt{<img/>: D=... people=... cycles=685304 fails=0 coverage\\_ok=1}. Lỗi nếu \\texttt{cycles >= 800000}.",
         "Verilator: 2.4 s/ảnh; lưu ý VCD full top rất lớn, nên ưu tiên \\texttt{corner0} hoặc \\texttt{img0000}."),
        ("tb/tb\\_regress.cpp \\& tb/sv/tb\\_regress.sv", "person\\_cnn\\_top (Mức 5)",
         "Đọc \\texttt{tb/image\\_list.txt} (1,946 mục: 918 dataset + 1,024 random + 4 corner). Hỗ trợ \\texttt{+START=} và \\texttt{+N=} để chia nhiều luồng song song.",
         "Lượt đầu chạy nhanh không bật kiểm tra tap từng tầng (chỉ so \\texttt{D, people, cycles}). Bất kỳ ảnh nào fail lập tức được \\textbf{chạy lại kèm full taps} để định vị chính xác (\\texttt{layer, stage, c, y, x}).",
         "In tổng kết \\texttt{tb\\_regress: 1946 images, 0 fails, cycles min=685304 max=685304 avg=685304}.",
         "Verilator: $\\sim$60 phút (chạy 4 mảnh song song còn $\\sim$15--20 phút)."),
        ("tb/person\\_cnn\\_all/tb\\_all\\_golden.cpp \\& tb/sv/tb\\_all\\_golden.sv", "person\\_cnn\\_top (Full Golden + SPI)",
         "Toàn bộ 1,946 ảnh trong \\texttt{tb/image\\_list.txt}, hỗ trợ chia khoảng \\texttt{+FIRST=..+LAST=} và cờ \\texttt{+SPI\\_ALL=1}.",
         "So khớp \\texttt{D, people, acc\\_fc0, acc\\_fc1}; thực hiện thêm lượt đọc kết quả SPI 48-bit đầy đủ kèm kiểm tra CRC-8 (init \\texttt{0xFF}) trên toàn bộ ảnh góc và mỗi ảnh thứ 128 (hoặc 100\\% khi bật \\texttt{+SPI\\_ALL=1}). Ghi nhận 4 nhóm functional coverage bins.",
         "In bảng \\texttt{===== FUNCTIONAL COVERAGE =====} và \\texttt{[FINISH] PASS images=... checks=...}.",
         "Thực chạy 4 chunk logs \\texttt{c0..c3.log} cho kết quả 1,946/1,946 PASS kể cả 1,946/1,946 SPI PASS."),
        ("tb/spi\\_collector\\_oversample/tb\\_spi\\_collector\\_oversample.sv", "spi\\_collector\\_oversample",
         "Không đọc tệp ngoài; tự sinh gói 32-bit, header \\texttt{0xA5}, gói lỗi CRC-4/header/sync, gói cụt và thừa xung SCK.",
         "14 nhóm test (đánh số 1--15, bỏ qua 9) kiểm tra toàn bộ FSM 3 trạng thái, \\texttt{accept=0}, \\texttt{hdr\\_seen\\_ff}, bộ đếm chẩn đoán \\texttt{pkt\\_cnt\\_ff} và bộ đếm lỗi bão hòa \\texttt{err\\_count}.",
         "Mỗi check tăng biến \\texttt{checks}; watchdog chống treo; kết thúc \\texttt{[FINISH] PASS checks=55}.",
         "Chạy bằng Verilator \\texttt{--binary --timing} hoặc iverilog; hỗ trợ target \\texttt{make wave}."),
        ("tb/spi\\_result\\_sender/tb\\_spi\\_result\\_sender.\\{cpp,sv\\}", "spi\\_result\\_sender",
         "Không đọc tệp ngoài; bơm các bộ \\texttt{(result, person, frame\\_err)} chuẩn, giá trị 0, toàn 1, walking bits.",
         "14 nhóm test gồm kiểm tra one-shot readback, CRC-8 init \\texttt{0xFF} (xác nhận $D=0\\Rightarrow$ \\texttt{0x39}), \\texttt{frame\\_start} hủy gói, abort tại bit 10 giữ gói retry, đọc khi chưa sẵn sàng, và bơm \\texttt{result\_valid} giữa lúc đang dịch (\\texttt{spi\_read\_inject}).",
         "Kết thúc \\texttt{[FINISH] PASS checks=113} trên cả hai bản C++ và SystemVerilog độc lập.",
         "Đảm bảo nhất quán 100\\% giữa mô hình 2 trạng thái (Verilator) và 4 trạng thái (iverilog)."),
        ("tb/spi\\_e2e/tb\\_spi\\_e2e.cpp \\& tb/sv/tb\\_spi\\_e2e.sv", "person\\_cnn\\_top (Chỉ chân SPI)",
         "Dùng golden \\texttt{corner0} ($D=-48,992$, \\texttt{person=0}).",
         "Thực thi 8 kịch bản lớn (A--H): khung sạch + one-shot, header sai, mất gói đầu, mất gói giữa, mất gói cuối + resync bằng header lặp, bơm gói trong \\texttt{T\_RUN}, guard 100 clk + header trong \\texttt{T\_RES}, và hủy đọc dở vẫn retry được.",
         "Bản C++ kết thúc \\texttt{[FINISH] PASS checks=38}. Chỉ truy cập các pad SPI, phản ánh đúng góc nhìn vi điều khiển ngoài.",
         "Verilator: 37 s. Lệnh: \\texttt{cd tb/spi\\_e2e \\&\\& make run}."),
        ("tb/person\\_cnn\\_spi/tb\\_person\\_cnn\\_spi.sv", "person\\_cnn\\_top (SV E2E)",
         "Dùng golden \\texttt{corner0}; mô hình SPI Mode 0 chính xác 50 MHz / 2.5 MHz.",
         "Bản SystemVerilog self-checking kiểm tra đầy đủ ma trận Test 0--8 (thêm ca Test 0 đọc trước khi có kết quả đảm bảo toàn 0 fail CRC).",
         "Kết thúc \\texttt{[FINISH] PASS checks=50} kèm watchdog.",
         "Lệnh: \\texttt{cd tb/person\\_cnn\\_spi \\&\\& make run}."),
        ("tb/synth\\_ready\\_smoke/smoke.cpp", "person\\_cnn\\_top\\_synth",
         "Đọc \\texttt{golden\\_output\\_mem/corner0\\_in.mem} và kiểm chứng gói phẳng \\texttt{synthesis\_ready/}.",
         "Chứng minh sau khi \\texttt{make\\_synthesis\\_ready.sh} sao chép phẳng RTL + đổi đường dẫn \\texttt{\$readmemh} + nối tắt toàn bộ cổng debug, thiết kế vẫn khởi động, tính toán và trả gói 48-bit CRC-8 hợp lệ.",
         "Kết thúc \\texttt{[FINISH] PASS}.",
         "Bước bắt buộc trước mỗi lần mở Quartus xuất bitstream \\texttt{person\_cnn.sof}."),
    ]

    for title, dut, data_src, logic, verdict, notes in entries:
        out.append(f"\\section{{{title}}}")
        out.append("\\begin{center}\\small")
        out.append("\\begin{tabularx}{\\textwidth}{@{}l X@{}}")
        out.append("\\toprule")
        out.append(f"\\textbf{{DUT / Phạm vi}} & {dut} \\\\")
        out.append("\\midrule")
        out.append(f"\\textbf{{Dữ liệu đầu vào}} & {data_src} \\\\")
        out.append(f"\\textbf{{Cơ chế kiểm tra}} & {logic} \\\\")
        out.append(f"\\textbf{{Tiêu chí PASS / Lỗi}} & {verdict} \\\\")
        out.append(f"\\textbf{{Thời gian \\& Vận hành}} & {notes} \\\\")
        out.append("\\bottomrule")
        out.append("\\end{tabularx}")
        out.append("\\end{center}")
        out.append("")

    # Also add a crisp troubleshooting section
    out.extend([
        "\\section{Quy trình gỡ lỗi chuẩn khi một testbench báo FAIL}",
        "Nhờ cấu trúc phân tầng từ Mức 1 đến Mức 5 và hai phía C++/SV, khi có bất kỳ sai lệch nào xảy ra, kỹ sư không phải mở ngay waveform khổng lồ của toàn mạng mà thực hiện theo đúng thứ tự thu hẹp phạm vi sau:",
        "\\begin{enumerate}",
        "  \\item \\textbf{Xác định tầng lỗi bằng \\texttt{tb\\_regress}:} Đọc dòng \\texttt{MISMATCH layer=L stage=S c=C y=Y x=X exp=E got=G} do chế độ tự chạy lại full-tap in ra.",
        "  \\item \\textbf{Nếu lỗi ở \\texttt{stage=acc}:} Kiểm tra lại \\texttt{tb\\_pe\\_lane} (Mức 1) $\\to$ địa chỉ đọc/padding trong \\texttt{conv\\_layer} $\\to$ thứ tự ring buffer ở \\texttt{tb\\_phase1} hoặc \\texttt{tb\\_phase2}.",
        "  \\item \\textbf{Nếu lỗi ở \\texttt{stage=q}:} Chạy \\texttt{tb\\_requant\\_pool} (Mức 2) để tách lỗi số học \\texttt{requant} (dấu/tràn/shift) khỏi lỗi đọc prefetch pooling \\texttt{dst\_rd\_data}.",
        "  \\item \\textbf{Nếu lỗi chỉ xảy ra qua SPI (không xảy ra ở core):} Cô lập lần lượt \\texttt{tb\\_spi\\_collector\\_oversample} $\\to$ \\texttt{tb\\_rx\\_proto} $\\to$ \\texttt{tb\\_spi\\_result\\_sender} $\\to$ \\texttt{tb\\_spi\\_e2e}.",
        "  \\item \\textbf{Khi bắt buộc soi sóng:} Chỉ xuất VCD cho đúng 1 tầng hoặc 1 test đơn vị bằng \\texttt{make -C tb/sv run-tb\\_rx\\_proto ARGS=\"+WAVE=1\"} hoặc \\texttt{make -C tb/sv vlwave-tb\\_pe\\_lane}, giúp tệp VCD gọn nhẹ và mở tức thì trên GTKWave.",
        "\\end{enumerate}",
        "",
    ])

    with open(os.path.join(OUT, "ch09c_tb_scenarios_detail.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote ch09c_tb_scenarios_detail.tex ({len(entries)} testbench suites)")


if __name__ == "__main__":
    gen_ch02b()
    gen_ch08d()
    gen_ch09c()
