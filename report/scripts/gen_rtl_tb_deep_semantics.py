#!/usr/bin/env python3
"""Generate two deep, meaningful, appendix-free chapters directly from RTL & TB sources:
  1. ch08e_rtl_signal_semantics.tex     - Internal registers, localparams, functions, always-blocks for all 19 RTL modules
  2. ch09d_tb_assertions_coverage.tex   - Detailed task/check/assertion inventory & RTL<->TB coverage matrix
"""
import glob
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PCA = os.path.join(ROOT, "person_cnn_accelarator")
OUT = os.path.join(ROOT, "report", "chapters")


def tex_esc(s):
    s = str(s).strip()
    s = s.replace("`", "'")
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
          .replace("×", "$\\times$")
          .replace("≤", "$\\le$")
          .replace("≥", "$\\ge$")
          .replace("≠", "$\\neq$")
          .replace("±", "$\\pm$")
          .replace("—", "---")
          .replace("–", "--"))
    return s


# Clean Vietnamese semantic hints for internal registers/wires
REG_HINTS = {
    "tstate": "Trạng thái hiện tại của FSM top-level (T\\_IDLE..T\\_GAP).",
    "gap_cnt": "Bộ đếm 7-bit cho khoảng bảo vệ T\\_GAP (0..99, đủ 100 chu kỳ = 2 us @ 50 MHz).",
    "frame_err_ff": "Cờ lỗi dính theo khung: xóa bởi header 0xA5, gài lên 1 bởi bất kỳ err\\_pulse nào trong img\\_phase.",
    "result_valid_ff": "Xung 1 chu kỳ trễ sau T\\_DEC nhằm đảm bảo people và fc\\_D đã ổn định trước khi sender chốt.",
    "rx_bank_d": "Thanh ghi trễ 1 chu kỳ chọn ngân hàng u\\_b0/u\\_b1 tương ứng với độ trễ đọc M9K trong pha RX.",
    "state": "Thanh ghi trạng thái hiện tại của FSM nội bộ module.",
    "x": "Chỉ số cột không gian hiện tại trong hàng (0..cfg\\_hw-1).",
    "g": "Chỉ số nhóm 8 kênh đầu ra hiện tại (0..cfg\\_groups-1).",
    "a_ci": "Chỉ số kênh đầu vào đang phát địa chỉ đọc (look-ahead).",
    "a_k": "Chỉ số tap kernel 3x3 đang phát (0..8 $\\to$ ky, kx).",
    "ac_cnt": "Bộ đếm số tap đã thực sự tích lũy vào pe\\_array.",
    "issue_cnt": "Bộ đếm số tap đã phát địa chỉ đọc sang bộ nhớ và weight\\_rom.",
    "pix_p": "Thanh ghi pipeline giữ pixel đầu vào đã giải nén (6-bit) gửi tới pe\\_array.",
    "codes_p": "Thanh ghi pipeline giữ từ trọng số 32-bit đọc từ weight\\_rom (8 mã x 4-bit).",
    "valid_p": "Cờ pipeline cũ (Quartus warning 10036: đã thay bằng tap\\_v\\_p).",
    "tap_v": "Cờ hợp lệ tap đang phát (trước trễ RAM).",
    "tap_v_q": "Bản sao trễ trung gian cờ hợp lệ tap.",
    "tap_v_p": "Cờ cho phép cộng dồn vào pe\\_array khớp chính xác thời điểm pix\\_p/codes\\_p hợp lệ.",
    "wgt_base": "Địa chỉ cơ sở của nhóm 8 kênh hiện tại trong weight\\_rom (tăng thêm 9*cfg\\_cin mỗi nhóm).",
    "iss": "Chỉ số lane đang phát vào bộ requant chia sẻ trong pha DRAIN (0..7).",
    "flush": "Bộ đếm xả pipeline requant/pool sau khi phát xong lane 7 (1..3).",
    "valid_d": "Cờ in\\_bounds trễ 1 chu kỳ khớp với src\\_word đọc từ M9K (nếu 0 thì ép pixel về 0).",
    "nib_d": "Cờ chọn nibble thấp/cao trễ 1 chu kỳ khi tầng L0 đọc ảnh 4-bit đóng gói.",
    "p1_lo": "Thanh ghi tích từng phần acc\\_lo * m (29-bit, đóng gói vào DSP18 \\#1).",
    "p1_hi": "Thanh ghi tích từng phần acc\\_hi * m (28-bit, đóng gói vào DSP18 \\#2).",
    "bq1": "Bản sao pipeline của bias BatchNorm gấp Bq[c] (30-bit có dấu).",
    "c1": "Chỉ số kênh đầu ra tầng pipeline S1.",
    "a1": "Địa chỉ ghi đích tầng pipeline S1.",
    "v1": "Cờ hợp lệ tầng pipeline S1.",
    "q2": "Activation 6-bit sau bước cộng Bq, dịch 2 bậc và kẹp [0,63] (S2).",
    "c2": "Chỉ số kênh đầu ra tầng pipeline S2 (dùng cho prefetch pool).",
    "a2": "Địa chỉ đích tầng pipeline S2 (cũng nối ra dst\\_rd\\_addr cho prefetch).",
    "v2": "Cờ hợp lệ tầng pipeline S2.",
    "q3": "Activation 6-bit tầng S3 (sẵn sàng gộp max pool ngang/dọc).",
    "c3": "Chỉ số kênh đầu ra tầng S3 (kiểm tra c3 < cfg\\_cout để lọc lane dư).",
    "a3": "Địa chỉ ghi đích cuối cùng tầng S3.",
    "v3": "Cờ hợp lệ tầng S3.",
    "hold": "Mảng đệm ngang 32x6-bit lưu giá trị cột chẵn tạm thời cho Max Pooling 2x2.",
    "S": "Mảng 29 thanh ghi 16-bit cộng dồn trực tiếp tổng không gian GAP cho tầng L4.",
    "acc": "Mảng 8 thanh ghi tích lũy 24-bit có dấu (192 FF) cho 8 PE lane song song.",
    "kind": "Mã loại job hiện tại trong job\\_sched (K\\_L0A..K\\_L4L).",
    "q": "Chỉ số hàng pooled L1 đang điều phối ở Pha 1 (0..16).",
    "next_l0": "Chỉ số hàng pooled L0 kế tiếp cần sinh trong Pha 1.",
    "pq": "Chỉ số hàng pooled L3 đang điều phối ở Pha 2 (0..8).",
    "next_l2": "Chỉ số hàng L2 kế tiếp cần sinh trong Pha 2.",
    "last_l4": "Cờ đánh dấu đã phát job L4 cuối cùng (hàng 7, K\\_L4L).",
    "fcw": "Bảng 58 mã trọng số FC 4-bit ép vào logic (ramstyle=logic, 0 M9K).",
    "active": "Cờ báo gap\\_fc đang trong 30 chu kỳ tính điểm số FC.",
    "finished": "Cờ báo đã hoàn tất phân loại (giữ mức 1 cho đến lần start sau).",
    "c": "Bộ đếm kênh đang đọc/tích lũy trong gap\\_fc (0..29).",
    "a0": "Bộ tích lũy điểm số lớp 0 (no\\_person, 32-bit có dấu).",
    "a1": "Bộ tích lũy điểm số lớp 1 (person, 32-bit có dấu).",
    "p0_r": "Thanh ghi trung gian tích dịch bit lớp 0 nhằm cắt đường tới hạn 50 MHz.",
    "p1_r": "Thanh ghi trung gian tích dịch bit lớp 1 nhằm cắt đường tới hạn 50 MHz.",
    "ready": "Thanh ghi chốt hoàn tất khung ảnh trong rx\\_buffer (lái ra frame\\_ready).",
    "cw_addr": "Địa chỉ từ nhớ 11-bit hiện nằm trong write cache 1 từ.",
    "cw_data": "Dữ liệu 9-bit đã trộn hiện nằm trong write cache 1 từ.",
    "pend_pix": "Giá trị pixel 4-bit đầu tiên đang đợi kết quả đọc M9K quay về để trộn.",
    "pend_nib": "Vị trí nibble (chẵn/lẻ) của pixel đang đợi trộn.",
    "sck_meta_ff": "Tầng FF thứ nhất đồng bộ chân sck bất đồng bộ (giảm xác suất metastability).",
    "sck_sync_ff": "Tầng FF thứ hai cung cấp giá trị sck ổn định cho miền 50 MHz.",
    "sck_prev_ff": "Giá trị sck trễ 1 chu kỳ dùng phát hiện cạnh lên (sck\\_rise).",
    "mosi_meta_ff": "Tầng FF thứ nhất đồng bộ chân mosi (trễ cân bằng với sck).",
    "mosi_sync_ff": "Tầng FF thứ hai cung cấp dữ liệu mosi ổn định cùng chu kỳ sck\\_rise.",
    "cs_meta_ff": "Tầng FF thứ nhất đồng bộ chân cs bất đồng bộ (reset về 1 = idle high).",
    "cs_sync_ff": "Tầng FF thứ hai cung cấp tín hiệu chọn chip ổn định cho FSM SPI.",
    "state_ff": "Thanh ghi trạng thái hiện tại của FSM giao thức SPI.",
    "bit_cnt_ff": "Bộ đếm số bit đã nhận (0..31 cho RX) hoặc đã phát (0..47 cho TX).",
    "sr_ff": "Thanh ghi dịch MSB-first 32-bit thu gói pixel từ MOSI.",
    "hdr_seen_ff": "Cờ xác nhận đã nhận header 0xA5 hợp lệ cho khung hiện tại (tự xóa sau pixel cuối).",
    "pkt_cnt_ff": "Bộ đếm chẩn đoán số gói hợp lệ kể từ (0,0) (không điều khiển ranh giới khung).",
    "res_ff": "Thanh ghi chốt \\{frame\\_err, person, result[31:0]\\} (34-bit) khi result\\_valid=1.",
    "res_pend_ff": "Cờ báo có kết quả mới đang chờ lúc cs cao để nạp vào tx\\_ff.",
    "tx_ff": "Bản gốc gói 48-bit \\{D, person, frame\\_err, 6'b0, crc8\\}; giữ nguyên nếu bị abort giữa chừng.",
    "tx_sr_ff": "Bản sao riêng dùng dịch từng bit trong một giao dịch đọc; bỏ đi nếu abort.",
    "tx_loaded_ff": "Cờ xác nhận tx\\_ff đang chứa gói hợp lệ sẵn sàng phục vụ đọc một lần.",
    "mem": "Mảng bộ nhớ SRAM suy luận thành khối M9K thực (đọc/ghi đồng bộ).",
    "dout_r": "Thanh ghi đầu ra đọc đồng bộ (1 chu kỳ latency) bắt buộc để suy luận M9K.",
    "lo_mem": "Ngân hàng thấp weight\\_rom (2048 x 32-bit = đúng 8 M9K hiệu suất 100\\%).",
    "hi_mem": "Ngân hàng cao weight\\_rom (481/512 x 32-bit = đúng 2 M9K).",
    "lo_q": "Dữ liệu đọc trễ 1 chu kỳ từ lo\\_mem.",
    "hi_q": "Dữ liệu đọc trễ 1 chu kỳ từ hi\\_mem.",
    "sel_q": "Bit chọn addr[11] được đăng ký 1 chu kỳ để khớp đúng độ trễ với lo\\_q/hi\\_q.",
    "M0": "Bảng hệ số nhân M của tầng L0 (khai báo [0:31], khởi tạo 8 kênh hợp lệ, 16-bit có dấu, ép logic).",
    "M1": "Bảng hệ số nhân M của tầng L1 (khai báo [0:31], khởi tạo 16 kênh hợp lệ, 16-bit có dấu, ép logic).",
    "M2": "Bảng hệ số nhân M của tầng L2 (khai báo [0:31], khởi tạo 23 kênh v1 / 24 kênh v2, 16-bit có dấu, ép logic).",
    "M3": "Bảng hệ số nhân M của tầng L3 (khai báo [0:31], khởi tạo 31 kênh v1 / 29 kênh v2, 16-bit có dấu, ép logic).",
    "M4": "Bảng hệ số nhân M của tầng L4 (khai báo [0:31], khởi tạo 29 kênh hợp lệ, 16-bit có dấu, ép logic).",
    "B0": "Bảng bias gấp Bq của tầng L0 (khai báo [0:31], khởi tạo 8 kênh hợp lệ, 30-bit có dấu, ép logic).",
    "B1": "Bảng bias gấp Bq của tầng L1 (khai báo [0:31], khởi tạo 16 kênh hợp lệ, 30-bit có dấu, ép logic).",
    "B2": "Bảng bias gấp Bq của tầng L2 (khai báo [0:31], khởi tạo 23 kênh v1 / 24 kênh v2, 30-bit có dấu, ép logic).",
    "B3": "Bảng bias gấp Bq của tầng L3 (khai báo [0:31], khởi tạo 31 kênh v1 / 29 kênh v2, 30-bit có dấu, ép logic).",
    "B4": "Bảng bias gấp Bq của tầng L4 (khai báo [0:31], khởi tạo 29 kênh hợp lệ, 30-bit có dấu, ép logic).",
}

# Module-specific overrides for variables sharing names across modules or function locals / always @*
MOD_REG_HINTS = {
    ("spi_collector_oversample", "bit_cnt_ff"): "Bộ đếm số bit đã nhận trong khung SPI hiện tại (0..31 cho gói pixel, kiểm tra mốc 7 cho header 0xA5).",
    ("spi_result_sender", "bit_cnt_ff"): "Bộ đếm số bit đã phát trên \\texttt{spi\\_miso} (0..47).",
    ("spi_collector_oversample", "c"): "Biến cục bộ 4-bit (tổ hợp, không phải FF) giữ thanh ghi dịch tạm trong hàm \\texttt{crc4}.",
    ("spi_collector_oversample", "msb"): "Biến cục bộ 1-bit (tổ hợp, không phải FF) giữ bit MSB tạm trong vòng lặp hàm \\texttt{crc4}.",
    ("spi_collector_oversample", "state_ns"): "Net tổ hợp (\\texttt{always @*}) xác định trạng thái kế tiếp của FSM RX.",
    ("spi_result_sender", "c"): "Biến cục bộ 8-bit (tổ hợp, không phải FF) giữ thanh ghi dịch tạm trong hàm \\texttt{crc8}.",
    ("spi_result_sender", "msb"): "Biến cục bộ 1-bit (tổ hợp, không phải FF) giữ bit MSB tạm trong vòng lặp hàm \\texttt{crc8}.",
    ("spi_result_sender", "state_ns"): "Net tổ hợp (\\texttt{always @*}) xác định trạng thái kế tiếp của FSM TX.",
    ("conv_layer", "a1"): "Địa chỉ ghi đích tầng pipeline S1 (12-bit, trễ 1 chu kỳ so với \\texttt{addr\\_iss}).",
    ("conv_layer", "addr_iss"): "Net tổ hợp (\\texttt{always @*}) chọn địa chỉ ghi đích \\texttt{e0/e1/e2/e3} theo tầng hiện tại.",
    ("gap_fc", "sh"): "Biến cục bộ 6-bit (tổ hợp, không phải FF) tính độ dịch \\texttt{7 - e} (bằng 0 khi \\texttt{e=0}) trong hàm \\texttt{prod}.",
    ("gap_fc", "mag"): "Biến cục bộ 21-bit (tổ hợp, không phải FF) giữ biên độ \\texttt{sv << sh} trước khi gắn dấu trong hàm \\texttt{prod}.",
}


def parse_rtl_internals(vpath):
    with open(vpath, encoding="utf-8", errors="replace") as f:
        text = f.read()
    # Skip module header port list
    m_hdr = re.search(r"\bmodule\s+\w+\s*(?:#\s*\(.*?\))?\s*\(.*?\)\s*;", text, re.S)
    body = text[m_hdr.end():] if m_hdr else text

    lparams = []
    regs = []
    funcs = []
    insts = []
    n_always = len(re.findall(r"\balways\s*@", body))

    for raw in body.splitlines():
        line = raw.strip()
        if line.startswith("//"):
            continue
        cmt = ""
        if "//" in line:
            line, cmt = line.split("//", 1)
            cmt = cmt.strip()
        if line.startswith("localparam"):
            lp = line.rstrip(";").strip()
            lparams.append((lp, cmt))
        elif re.match(r"^(\(\*.*?\*\)\s*)?reg\b", line):
            r = re.sub(r"\(\*.*?\*\)\s*", "", line).rstrip(";").strip()
            # extract width and variable names
            rm = re.match(r"^reg\s+(signed\s+)?(\[[^\]]+\]\s*)?(.+)$", r)
            if rm:
                sgn = "signed " if rm.group(1) else ""
                wd = (rm.group(2) or "1-bit").strip()
                decl = rm.group(3)
                # split by comma safely
                for part in decl.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    nm = re.match(r"^(\w+)(\s*\[[^\]]+\])?", part)
                    if nm:
                        vname = nm.group(1)
                        arr = (nm.group(2) or "").strip()
                        wfull = (sgn + wd + (" " + arr if arr else "")).strip()
                        regs.append((vname, wfull, cmt))
        elif line.startswith("function"):
            fn = line.rstrip(";").strip()
            funcs.append(fn)

    # Find submodule instantiations
    known = {
        "layer_cfg", "rx_buffer", "spi_collector_oversample", "spi_result_sender",
        "conv_layer", "mem_bank6", "mem_t1", "job_sched", "gap_fc", "pe_array",
        "pe_lane", "weight_rom", "bn_rom", "requant", "pool_unit", "person_cnn_top"
    }
    for m in re.finditer(r"^\s*([a-z_][a-z0-9_]*)\s+(?:#\s*\([^;]*\)\s*)?(\w+)\s*\(", body, re.M):
        mod, inst = m.group(1), m.group(2)
        if mod in known:
            insts.append((mod, inst))

    return lparams, regs, funcs, insts, n_always


def gen_ch08e():
    rtl_list = [
        ("person_cnn_top_synth", "synthesis_ready/person_cnn_top_synth.v"),
        ("person_cnn_top", "rtl/person_cnn_top.v"),
        ("spi_collector_oversample", "rtl/spi_collector_oversample.v"),
        ("spi_result_sender", "rtl/spi_result_sender.v"),
        ("rx_buffer", "rtl/rx_buffer.v"),
        ("conv_layer", "rtl/conv_layer.v"),
        ("pe_array", "rtl/pe_array.v"),
        ("pe_lane", "rtl/pe_lane.v"),
        ("requant", "rtl/requant.v"),
        ("pool_unit", "rtl/pool_unit.v"),
        ("requant_pool_top", "rtl/requant_pool_top.v"),
        ("job_sched", "rtl/job_sched.v"),
        ("gap_fc", "rtl/gap_fc.v"),
        ("layer_cfg", "rtl/layer_cfg.v"),
        ("mem_bank6", "rtl/mem_bank6.v"),
        ("mem_t1", "rtl/mem_t1.v"),
        ("weight_rom", "rtl/weight_rom.v"),
        ("bn_rom", "rtl/bn_rom.v"),
        ("addr_gen", "rtl/addr_gen.v"),
    ]
    out = [
        "\\chapter[Từ điển thanh ghi nội bộ 19 module RTL]{Từ điển Thanh ghi Nội bộ, Hằng số và Cấu trúc Bên trong 19 Module RTL}",
        "\\label{ch:rtl_internals}",
        "",
        "Để hỗ trợ kỹ sư đọc, gỡ lỗi trên waveform hoặc chỉnh sửa bất kỳ module nào trong \\texttt{person\_cnn\_accelarator}, chương này giải thích chi tiết ý nghĩa của \\textbf{mọi thanh ghi nội bộ (\\texttt{reg}), hằng số \\texttt{localparam}, hàm tổ hợp (\\texttt{function}), số khối \\texttt{always} và danh sách submodule con} bên trong toàn bộ 19 tệp Verilog.",
        "",
    ]
    for mod, rel in rtl_list:
        lparams, regs, funcs, insts, n_always = parse_rtl_internals(os.path.join(PCA, rel))
        out.append(f"\\section{{Cấu trúc nội bộ: \\texttt{{{tex_esc(mod)}}}}}")
        out.append(f"\\noindent\\textbf{{Tệp nguồn:}} \\texttt{{{tex_esc(rel)}}} \\hfill \\textbf{{Số khối \\texttt{{always}}:}} {n_always} \\hfill \\textbf{{Số khai báo \\texttt{{reg}} (gồm tổ hợp/hàm):}} {len(regs)}")
        out.append("")
        if insts:
            out.append("\\noindent\\textbf{Các khối con được instantiate:} " + ", ".join(f"\\texttt{{{tex_esc(i)}}} (\\texttt{{{tex_esc(m)}}})" for m, i in insts) + ".")
            out.append("")
        if funcs:
            out.append("\\noindent\\textbf{Hàm nội bộ (\\texttt{function}):} " + "; ".join(f"\\texttt{{{tex_esc(fn)}}}" for fn in funcs) + ".")
            out.append("")
        if lparams:
            out.append("\\begin{center}\\scriptsize\\begin{tabularx}{\\textwidth}{@{}p{7.6cm} X@{}}\\toprule")
            out.append("\\textbf{Khai báo \\texttt{localparam}} & \\textbf{Ghi chú / Ý nghĩa} \\\\ \\midrule")
            for lp, cmt in lparams:
                out.append(f"\\texttt{{{tex_esc(lp)}}} & {tex_esc(cmt) if cmt else 'Hằng số điều khiển/mã hóa nội bộ.'} \\\\")
            out.append("\\bottomrule\\end{tabularx}\\end{center}")
        if regs:
            out.append("\\begin{longtable}{@{}l p{3.1cm} p{8.8cm}@{}}")
            out.append(f"\\caption{{Từ điển thanh ghi và mảng nội bộ của \\texttt{{{tex_esc(mod)}}}}}\\label{{tab:regs_{mod}}}\\\\")
            out.append("\\toprule \\textbf{Tên thanh ghi} & \\textbf{Độ rộng / Kích thước} & \\textbf{Ý nghĩa thiết kế} \\\\ \\midrule\\endfirsthead")
            out.append("\\toprule \\textbf{Tên thanh ghi} & \\textbf{Độ rộng / Kích thước} & \\textbf{Ý nghĩa thiết kế} \\\\ \\midrule\\endhead")
            out.append("\\bottomrule\\endlastfoot")
            for vn, wd, cmt in regs:
                desc = MOD_REG_HINTS.get((mod, vn), REG_HINTS.get(vn, tex_esc(cmt) if cmt else "Biến thanh ghi / cờ điều khiển nội bộ (hoặc net tổ hợp trong khối always @*)."))
                out.append(f"\\texttt{{{tex_esc(vn)}}} & \\texttt{{{tex_esc(wd)}}} & {desc} \\\\")
            out.append("\\end{longtable}")
        elif not lparams and not insts:
            out.append("Module thuần tổ hợp không chứa thanh ghi hay khối con nội bộ; toàn bộ hành vi được xác định trực tiếp từ bảng cổng ở Chương~\\ref{ch:rtl_catalog}.")
            out.append("")
        out.append("")

    with open(os.path.join(OUT, "ch08e_rtl_signal_semantics.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote ch08e_rtl_signal_semantics.tex ({len(rtl_list)} modules)")


# ------------------------------------------------------------------
# 2. ch09d_tb_assertions_coverage.tex
# ------------------------------------------------------------------
def extract_tb_checks(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    funcs = []
    checks = []
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if re.match(r"^(static\s+)?(void|int|bool|task|function|uint\d+_t|int64_t)\s+\w+", s) and len(s) < 95:
            funcs.append((i, s))
        # Capture error/check assertion messages
        m_c = re.search(r'check\s*\([^,]+,[^,]+,\s*"([^"]+)"', s)
        if m_c:
            checks.append((i, m_c.group(1)))
            continue
        m_p = re.search(r'(?:printf|\$display)\s*\(\s*"([^"]*?(?:MISMATCH|ERROR|FAIL|RX\d|wrong|not |did not|never|unexpected|cleared|zero|invalid|stuck)[^"]*)"', s)
        if m_p:
            msg = m_p.group(1).replace("\\n", "").strip()
            if msg and "[FINISH]" not in msg and len(msg) < 105:
                checks.append((i, msg))
    return len(lines), funcs, checks


def gen_ch09d():
    tb_list = [
        ("person_cnn_accelarator/tb/tb_common.h", "Khung C++ dùng chung"),
        ("person_cnn_accelarator/tb/tb_runner.h", "Runner C++ qua SPI"),
        ("person_cnn_accelarator/tb/tb_pe_lane.cpp", "Unit TB pe_lane (C++)"),
        ("person_cnn_accelarator/tb/tb_requant_pool.cpp", "Unit TB requant/pool (C++)"),
        ("person_cnn_accelarator/tb/tb_rx_proto.cpp", "Unit TB rx_buffer (C++)"),
        ("person_cnn_accelarator/tb/tb_proto_top.cpp", "Top SPI proto (C++)"),
        ("person_cnn_accelarator/tb/tb_layer.cpp", "Per-layer tap check (C++)"),
        ("person_cnn_accelarator/tb/tb_phase1.cpp", "Phase 1 fuse check (C++)"),
        ("person_cnn_accelarator/tb/tb_phase2.cpp", "Phase 2 fuse check (C++)"),
        ("person_cnn_accelarator/tb/tb_top.cpp", "Full-network check (C++)"),
        ("person_cnn_accelarator/tb/tb_regress.cpp", "Regression 1,946 ảnh (C++)"),
        ("person_cnn_accelarator/tb/person_cnn_all/tb_all_golden.cpp", "Full golden + SPI + cov (C++)"),
        ("person_cnn_accelarator/tb/spi_e2e/tb_spi_e2e.cpp", "SPI E2E matrix (C++)"),
        ("person_cnn_accelarator/tb/spi_result_sender/tb_spi_result_sender.cpp", "Unit TB SPI TX (C++)"),
        ("person_cnn_accelarator/tb/synth_ready_smoke/smoke.cpp", "Smoke synthesis_ready (C++)"),
        ("person_cnn_accelarator/tb/sv/tb_common.svh", "Khung SV dùng chung"),
        ("person_cnn_accelarator/tb/sv/tb_runner.svh", "Runner SV qua SPI"),
        ("person_cnn_accelarator/tb/sv/tb_pe_lane.sv", "Unit TB pe_lane (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_requant_pool.sv", "Unit TB requant/pool (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_rx_proto.sv", "Unit TB rx_buffer (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_proto_top.sv", "Top SPI proto (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_regress.sv", "Regression 1,946 ảnh (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_all_golden.sv", "Full golden + SPI + cov (SV)"),
        ("person_cnn_accelarator/tb/sv/tb_spi_e2e.sv", "SPI E2E matrix (SV)"),
        ("person_cnn_accelarator/tb/spi_collector_oversample/tb_spi_collector_oversample.sv", "Unit TB SPI RX (SV)"),
        ("person_cnn_accelarator/tb/spi_result_sender/tb_spi_result_sender.sv", "Unit TB SPI TX (SV)"),
        ("person_cnn_accelarator/tb/person_cnn_spi/tb_person_cnn_spi.sv", "SPI E2E self-check (SV)"),
        ("person_cnn_accelarator/hardware_test/esp32_cnn_spi/host_test/test_proto.c", "ESP32 protocol unit (C)"),
        ("person_cnn_accelarator/hardware_test/esp32_cnn_spi/host_test/sim_fpga.c", "ESP32 vs FPGA model (C)"),
    ]

    out = [
        "\\chapter[Danh mục assertion và ma trận bao phủ RTL--TB]{Danh mục Assertion, Hàm Trợ giúp và Ma trận Bao phủ Chéo RTL -- Testbench}",
        "\\label{ch:tb_assertions}",
        "",
        "Chương này trích xuất tự động từ mã nguồn thực tế \\textbf{mọi hàm/task trợ giúp và mọi thông điệp kiểm tra (assertion/check)} của 29 tệp testbench/harness quan trọng nhất (gồm cả C++ Verilator, SystemVerilog và ESP32 PC host test), kèm theo \\textbf{ma trận bao phủ chéo 19 module RTL $\\times$ 8 nhóm testbench}.",
        "",
        "\\section{Ma trận bao phủ chéo RTL Module $\\leftrightarrow$ Testbench}",
        "Bảng~\\ref{tab:cross_cov_matrix} cho biết chính xác từng module RTL đang được kiểm chứng trực tiếp (\\textbf{D}), gián tiếp (\\textbf{I}), hay chưa có kiểm chứng (\\textbf{--}).",
        "",
        "\\begin{table}[htbp]",
        "\\centering",
        "\\caption{Ma trận bao phủ chéo giữa 19 module RTL và các nhóm testbench}",
        "\\label{tab:cross_cov_matrix}",
        "\\scriptsize",
        "\\begin{tabular}{@{}l c c c c c c c c@{}}",
        "\\toprule",
        "\\textbf{Module RTL} & \\textbf{PE/RQ} & \\textbf{RX} & \\textbf{SPI RX} & \\textbf{SPI TX} & \\textbf{Layer/Ph} & \\textbf{Top/Reg} & \\textbf{SPI E2E} & \\textbf{Smoke} \\\\",
        "\\midrule",
    ]
    mat = [
        ("person\\_cnn\\_top", "--", "--", "--", "--", "D", "D", "D", "I"),
        ("person\\_cnn\\_top\\_synth", "--", "--", "--", "--", "--", "--", "--", "D"),
        ("spi\\_collector\\_oversample", "--", "--", "D", "--", "I", "I", "I", "I"),
        ("spi\\_result\\_sender", "--", "--", "--", "D", "--", "I", "I", "I"),
        ("rx\\_buffer", "--", "D", "--", "--", "I", "I", "I", "I"),
        ("conv\\_layer", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("pe\\_array", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("pe\\_lane", "D", "--", "--", "--", "I", "I", "I", "I"),
        ("requant", "D", "--", "--", "--", "I", "I", "I", "I"),
        ("pool\\_unit", "D", "--", "--", "--", "I", "I", "I", "I"),
        ("requant\\_pool\\_top", "D", "--", "--", "--", "--", "--", "--", "--"),
        ("job\\_sched", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("gap\\_fc", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("layer\\_cfg", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("mem\\_bank6", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("mem\\_t1", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("weight\\_rom", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("bn\\_rom", "--", "--", "--", "--", "I", "I", "I", "I"),
        ("addr\\_gen", "--", "--", "--", "--", "--", "--", "--", "--"),
    ]
    for r in mat:
        out.append(" & ".join(r) + " \\\\")
    out.extend([
        "\\bottomrule",
        "\\end{tabular}",
        "\\par\\vspace{2pt}{\\footnotesize Ký hiệu: \\textbf{D} = Direct (kiểm thử trực tiếp DUT); \\textbf{I} = Indirect (kiểm thử thông qua module cấp trên); \\textbf{--} = Không tham gia.}",
        "\\end{table}",
        "",
        "\\section{Danh mục chi tiết hàm trợ giúp và assertion trên từng tệp testbench}",
    ])

    for rel, desc in tb_list:
        fullp = os.path.join(ROOT, rel)
        if not os.path.exists(fullp):
            continue
        nlines, funcs, checks = extract_tb_checks(fullp)
        short = os.path.basename(rel)
        out.append(f"\\subsection{{\\texttt{{{tex_esc(short)}}} --- {tex_esc(desc)} ({nlines} dòng)}}")
        out.append(f"\\noindent\\textbf{{Đường dẫn:}} \\texttt{{{tex_esc(rel)}}}")
        out.append("")
        if funcs:
            out.append("\\noindent\\textbf{Hàm / Task chính:} ")
            out.append("\\begin{itemize}\\scriptsize")
            for ln, sig in funcs[:18]:
                out.append(f"  \\item \\texttt{{L{ln}: {tex_esc(sig)}}}")
            out.append("\\end{itemize}")
        if checks:
            out.append("\\begin{longtable}{@{}r p{12.6cm}@{}}")
            out.append(f"\\caption{{Các kiểm tra / điều kiện báo lỗi trong \\texttt{{{tex_esc(short)}}}}}\\label{{tab:chk_{re.sub(r'[^a-zA-Z0-9]', '_', rel)}}}\\\\")
            out.append("\\toprule \\textbf{Dòng} & \\textbf{Thông điệp / Điều kiện kiểm chứng} \\\\ \\midrule\\endfirsthead")
            out.append("\\toprule \\textbf{Dòng} & \\textbf{Thông điệp / Điều kiện kiểm chứng} \\\\ \\midrule\\endhead")
            out.append("\\bottomrule\\endlastfoot")
            for ln, msg in checks[:30]:
                out.append(f"{ln} & \\texttt{{{tex_esc(msg)}}} \\\\")
            out.append("\\end{longtable}")
        if not funcs and not checks:
            out.append("Tệp gọn nhẹ đóng vai trò điểm vào (entry-point) chuyển cấu hình trực tiếp sang \\texttt{tb\\_runner}.")
            out.append("")

    with open(os.path.join(OUT, "ch09d_tb_assertions_coverage.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote ch09d_tb_assertions_coverage.tex ({len(tb_list)} files)")


if __name__ == "__main__":
    gen_ch08e()
    gen_ch09d()
