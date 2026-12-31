#!/usr/bin/env python3
"""Generate Chapter 8 (complete 19-module RTL catalog) and Appendices B & C."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PCA = os.path.join(ROOT, "person_cnn_accelarator")
OUT = os.path.join(ROOT, "report", "chapters")


def tex_esc(s):
    return (
        str(s)
        .replace("\\", "\\textbackslash{}")
        .replace("_", "\\_")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("#", "\\#")
        .replace("$", "\\$")
        .replace("~", "\\textasciitilde{}")
        .replace("^", "\\textasciicircum{}")
    )


def parse_ports(vpath):
    """Extract parameter and port declarations cleanly from Verilog file."""
    with open(vpath, encoding="utf-8", errors="replace") as f:
        text = f.read()
    # Find module header up to ');'
    m = re.search(r"\bmodule\s+(\w+)\s*(#\s*\((.*?)\))?\s*\((.*?)\)\s*;", text, re.S)
    if not m:
        return os.path.basename(vpath).replace(".v", ""), [], []
    modname = m.group(1)
    param_blk = m.group(3) or ""
    port_blk = m.group(4) or ""

    params = []
    for line in param_blk.splitlines():
        line = line.strip()
        if "parameter" in line:
            cmt = ""
            if "//" in line:
                line, cmt = line.split("//", 1)
                cmt = cmt.lstrip("! ").strip()
            line = line.rstrip(",").strip()
            params.append((line, cmt))

    ports = []
    for raw in port_blk.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        cmt = ""
        if "//" in line:
            line, cmt = line.split("//", 1)
            cmt = cmt.lstrip("! ").strip()
        line = line.rstrip(",").strip()
        pm = re.match(r"^(input|output|inout)\s+(wire|reg)?\s*(signed)?\s*(\[[^\]]+\])?\s*(.+)$", line)
        if not pm:
            continue
        direction, kind, sgn, width, names = pm.groups()
        width_s = (width or "1").strip()
        if width_s != "1":
            # compute human width
            wm = re.match(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", width_s)
            if wm:
                w = int(wm.group(1)) - int(wm.group(2)) + 1
                width_s = f"{w} ({width_s})"
        if sgn:
            width_s += " signed"
        for nm in [x.strip() for x in names.split(",") if x.strip()]:
            ports.append((nm, direction, (kind or "wire"), width_s, cmt))
    return modname, params, ports


def parse_doc_summary(modname):
    """Grab brief first descriptive paragraph from doc/<modname>.md if exists."""
    p = os.path.join(PCA, "doc", f"{modname}.md")
    if not os.path.exists(p):
        return ""
    with open(p, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    buf = []
    in_ov = False
    for l in lines:
        s = l.strip()
        if re.match(r"^##\s+1\.\s*(Overview|Tổng quan|Summary|Purpose|Module)", s, re.I):
            in_ov = True
            continue
        if in_ov:
            if s.startswith("## "):
                break
            if s.startswith("```") or s.startswith("|") or s.startswith("!"):
                break
            if s:
                buf.append(s)
                if len(" ".join(buf)) > 480:
                    break
    return " ".join(buf)


def get_entity_metrics():
    fit_path = os.path.join(PCA, "synthesis_ready", "person_cnn.fit.rpt")
    pow_path = os.path.join(PCA, "synth", "person_cnn_top", "power.rpt")
    pmap = {}
    with open(pow_path, encoding="latin-1", errors="replace") as f:
        plines = f.readlines()
    for i, l in enumerate(plines):
        if "Thermal Power Dissipation by Hierarchy" in l and i > 60:
            for row in plines[i+4:]:
                if "Value in parentheses" in row:
                    break
                if row.startswith(";"):
                    cols = [c.strip() for c in row.strip(";\n").split(";")]
                    if len(cols) >= 5 and "|" in cols[0]:
                        k = cols[0].strip("|").strip().split("|")[-1].strip()
                        base = k.split(":")[0].strip()
                        pmap[base] = cols[1]
            break
    emap = {}
    with open(fit_path, encoding="latin-1", errors="replace") as f:
        flines = f.readlines()
    for i, l in enumerate(flines):
        if "Fitter Resource Utilization by Entity" in l and i > 60:
            for row in flines[i+4:]:
                if row.startswith("+--"):
                    break
                if row.startswith(";"):
                    cols = [c.strip() for c in row.strip(";\n").split(";")]
                    if len(cols) >= 10:
                        k = cols[0].strip().strip("|").split("|")[-1].strip()
                        base = k.split(":")[0].strip()
                        if base not in emap:
                            emap[base] = (cols[1], cols[2], cols[4], cols[5], cols[6], pmap.get(base, "--"))
            break
    return emap


MODULES = [
    ("person_cnn_top_synth", "synthesis_ready/person_cnn_top_synth.v",
     "Wrapper tổng hợp cuối cùng phơi bày đúng 10 chân I/O chuẩn 3.3-V LVTTL trên EP4CE6E22C8 (PIN 24, 38, 39, 42, 43, 44, 46, 49, 50, 51). Tất cả các cổng debug của \\texttt{person\\_cnn\_top} được nối tắt hoặc để hở nội bộ.",
     "Không có FSM riêng; kết nối trực tiếp \\texttt{u\\_cnn}.", "Smoke test \\texttt{tb/synth\\_ready\\_smoke} PASS."),
    ("person_cnn_top", "rtl/person_cnn_top.v",
     "Module cấp cao nhất tích hợp toàn bộ hệ thống: định tuyến chip-select dùng chung (\\texttt{rx\_cs}, \\texttt{tx\_cs}), quản lý FSM 6 trạng thái (\\texttt{T\_IDLE..T\_GAP}), khoảng bảo vệ 100 chu kỳ sau khi đọc kết quả, cờ lỗi dính theo khung (\\texttt{frame\_err\_ff}), khối thu/phát SPI, bộ đệm nhận ảnh, động cơ tích chập, 4 ngân hàng RAM M9K, bộ lập lịch và khối GAP/FC.",
     "FSM 6 trạng thái (3-bit), \\texttt{gap\_cnt} (7-bit), thanh ghi \\texttt{spi\_busy}, \\texttt{people}, \\texttt{frame\_err\_ff}, \\texttt{result\_valid\_ff}.",
     "20/24 ca VPlan implemented; hồi quy 1,946/1,946 ảnh PASS; SPI E2E C++ 38/38, SV 50/50 PASS."),
    ("spi_collector_oversample", "rtl/spi_collector_oversample.v",
     "Khối thu SPI slave độc lập phía RX, lấy mẫu dư (oversampling) theo xung hệ thống 50 MHz qua bộ đồng bộ 2-FF (\\texttt{sck}, \\texttt{mosi}, \\texttt{cs}). Giải mã header 8-bit \\texttt{0xA5} (một mình trong một khoảng CS thấp) và 4,096 gói pixel 32-bit kèm kiểm tra sync nibble \\texttt{4'b1010}, các trường cố định và CRC-4 (đa thức \\texttt{0x3}, init \\texttt{0xF}).",
     "FSM 3 trạng thái (\\texttt{S\_IDLE}, \\texttt{S\_RECV}, \\texttt{S\_DONE}), thanh ghi dịch 32-bit, bộ đếm bit 6-bit, bộ đếm gói 12-bit, cờ \\texttt{hdr\_seen\_ff}, bộ đếm lỗi bão hòa 8-bit.",
     "14/21 ca VPlan implemented; unit TB SV đạt 55/55 checks PASS."),
    ("spi_result_sender", "rtl/spi_result_sender.v",
     "Khối phát SPI slave độc lập phía TX, chốt bộ \\texttt{\\{frame\_err, person, result[31:0]\\}}, tính CRC-8 (đa thức \\texttt{0x07}, init \\texttt{0xFF} để gói toàn 0 không hợp lệ) và dịch 48-bit ra \\texttt{spi\_miso} theo chuẩn MSB-first, mode 0. Hỗ trợ đọc một lần (one-shot): sau đủ 48 xung và CS lên cao, phát xung \\texttt{read\_done}, hạ \\texttt{result\_ready} và lái 0 cho mọi lần đọc sau.",
     "FSM 3 trạng thái (\\texttt{S\_IDLE}, \\texttt{S\_SHIFT}, \\texttt{S\_DONE}), thanh ghi chốt 34-bit, gói truyền 48-bit \\texttt{tx\_ff} và bản sao dịch \\texttt{tx\_sr\_ff}, bộ đếm bit 6-bit.",
     "14/21 ca VPlan implemented; unit TB C++ và SV mỗi bản đạt 113/113 checks PASS."),
    ("rx_buffer", "rtl/rx_buffer.v",
     "Bộ đệm nhận dòng pixel ngẫu nhiên ghi vào 2 ngân hàng ảnh đóng gói 2 pixel 4-bit/từ (\\texttt{u\_b0}, \\texttt{u\_b1}). Pipeline read-modify-write 1 chu kỳ kèm write cache 1 từ giúp xử lý 2 pixel liên tiếp cùng từ nhớ (\\texttt{same\_word}) mà không nghẽn luồng stream.",
     "FSM 7 trạng thái (\\texttt{S\_IDLE}, \\texttt{S\_RX}, \\texttt{S\_RD}, \\texttt{S\_CACHE}, \\texttt{S\_RD\_L}, \\texttt{S\_CACHE\_L}, \\texttt{S\_READY}), thanh ghi \\texttt{cw\_addr[10:0]}, \\texttt{cw\_data[8:0]}.",
     "7/12 ca VPlan implemented; \\texttt{tb\_rx\_proto} đạt 7/7 kịch bản PASS."),
    ("conv_layer", "rtl/conv_layer.v",
     "Động cơ tích chập theo hàng hợp nhất (row-based fused conv engine). Điều khiển \\texttt{pe\_array} 8 lane, \\texttt{weight\_rom}, \\texttt{bn\_rom}, bộ tái lượng tử hóa chia sẻ thời gian (4 DSP9 = 2 DSP18), gộp max pooling $2\\times 2$ ngay trong pha DRAIN qua \\texttt{hold[0:31]} + prefetch RAM, và cộng dồn trực tiếp mảng \\texttt{S[0:28]} cho tầng L4.",
     "FSM 5 trạng thái (\\texttt{IDLE}, \\texttt{CLR}, \\texttt{ACC}, \\texttt{DRAIN}, \\texttt{DONE}), pipeline 4 tầng requant/pool, mảng \\texttt{hold[0:31]} (6-bit) và \\texttt{S[0:28]} (16-bit).",
     "4/18 ca VPlan implemented (kiểm tra qua tap ở \\texttt{tb\_layer/phase1/phase2/top}); chưa có unit TB riêng."),
    ("pe_array", "rtl/pe_array.v",
     "Mảng 8 phần tử xử lý song song (\\texttt{generate} 8 instance \\texttt{pe\_lane}) nhận chung 1 pixel \\texttt{x[5:0]} (broadcast) và từ trọng số đóng gói \\texttt{codes[31:0]}. Chứa 8 thanh ghi tích lũy 24-bit có dấu hỗ trợ xóa đồng bộ (\\texttt{clear}) và cho phép tích lũy (\\texttt{en}).",
     "8 thanh ghi \\texttt{acc[0:7]} $\\times$ 24-bit = 192 flip-flop.",
     "2/12 ca VPlan implemented (gián tiếp qua top benches)."),
    ("pe_lane", "rtl/pe_lane.v",
     "Đơn vị tính toán tổ hợp cốt lõi giải mã 1 mã trọng số Power-of-2 4-bit \\texttt{[s, e2, e1, e0]} thành phép dịch trái $x \\ll (7-e)$ (hoặc 0 khi $e=0$), đổi dấu theo bit \\texttt{s} và cộng vào \\texttt{acc\_in[23:0]} với luật wrap modulo $2^{24}$. Không sử dụng bộ nhân DSP.",
     "Thuần tổ hợp (0 register, 0 DSP9, 56--58 LC/lane).",
     "2/13 ca VPlan implemented; \\texttt{tb\_pe\_lane} kiểm chứng 100,000 vector ngẫu nhiên PASS."),
    ("requant", "rtl/requant.v",
     "Khối tái lượng tử hóa BatchNorm độc lập mô phỏng chính xác phép tính \\texttt{acc*M + Bq} trong thanh ghi 41-bit có dấu bằng kỹ thuật tách nhân $13\\times 16$ và $12\\times 16$, phát hiện dấu âm, cờ tràn \\texttt{ovf} cho bit $\\ge SH+6$, dịch thô bước 8 rồi dịch mịn bước 0..7 và kẹp về $[0, 63]$.",
     "Thuần tổ hợp (phiên bản pipeline trong \\texttt{conv\_layer.v} có chèn thanh ghi giữa S0--S1--S2--S3).",
     "2/20 ca VPlan implemented; \\texttt{tb\_requant\_pool} khớp 5 tầng của \\texttt{img0000} PASS."),
    ("pool_unit", "rtl/pool_unit.v",
     "Khối tổ hợp so sánh tìm giá trị cực đại của 4 đầu vào 6-bit (cửa sổ Max Pooling $2\\times 2$) theo cấu trúc cây 2 tầng \\texttt{ab = max(a,b)}, \\texttt{cd = max(c,d)}, \\texttt{y = max(ab,cd)}.",
     "Thuần tổ hợp (0 register).",
     "2/16 ca VPlan implemented qua \\texttt{tb\_requant\_pool}."),
    ("requant_pool_top", "rtl/requant_pool_top.v",
     "Wrapper kiểm thử mức 2 ghép nối \\texttt{requant} và \\texttt{pool\_unit} thành một DUT duy nhất cho \\texttt{tb\_requant\_pool}. Không được instantiate trong \\texttt{person\_cnn\_top}.",
     "Wrapper tổ hợp.",
     "2/11 ca VPlan implemented; \\texttt{tb\_requant\_pool} PASS."),
    ("job_sched", "rtl/job_sched.v",
     "Bộ lập lịch fuse theo hàng hai pha: Pha 1 xen kẽ L0 và L1 (64+32 = 96 job), Pha 2 xen kẽ L2, L3 và L4 (16+16+8 = 40 job). Đảm bảo thứ tự dữ liệu trên ring buffer 4 hàng qua barrier \\texttt{job\_done}, sau cùng phát \\texttt{fc\_start} và chờ \\texttt{fc\_done}.",
     "FSM 9 trạng thái (4-bit), thanh ghi \\texttt{kind}, \\texttt{q}, \\texttt{next\_l0}, \\texttt{pq}, \\texttt{next\_l2}, \\texttt{last\_l4}.",
     "0/12 ca trực tiếp (đã kiểm chứng gián tiếp trên toàn bộ 1,946 ảnh qua \\texttt{tb\_regress})."),
    ("gap_fc", "rtl/gap_fc.v",
     "Thực thi tầng Fully Connected 2 lớp trên 29 tổng không gian $S[0..28]$ bằng shift-add không dùng DSP, có chèn 1 tầng thanh ghi trung gian \\texttt{p0\_r, p1\_r} để đạt timing 50--80 MHz. So sánh \\texttt{D = a1 - a0 > 2688} để phát tín hiệu \\texttt{people}.",
     "Bảng \\texttt{fcw[0:57]} ép \\texttt{ramstyle=logic}; thanh ghi \\texttt{a0, a1, p0\_r, p1\_r} (32-bit), \\texttt{c[5:0]}, \\texttt{active}, \\texttt{finished}.",
     "0/12 ca trực tiếp (đã kiểm chứng gián tiếp trên 1,946/1,946 ảnh)."),
    ("layer_cfg", "rtl/layer_cfg.v",
     "Bảng tra hằng số cấu hình tổ hợp cho 5 tầng mạng đã cắt tỉa: $(C_{\\text{in}}, C_{\\text{out}}, H=W, \\text{groups}, \\text{pool})$. Chiếm chỉ 7 Logic Cells.",
     "Thuần tổ hợp.",
     "0/13 ca trực tiếp (gián tiếp qua top benches)."),
    ("mem_bank6", "rtl/mem_bank6.v",
     "Ngân hàng RAM M9K Simple Dual-Port $1024\\times 9$-bit có registered read (1 cổng ghi + 1 cổng đọc đồng thời). Được instantiate 3 lần (\\texttt{u\_b0}, \\texttt{u\_b1}, \\texttt{u\_b2}) để phục vụ tái sử dụng bộ nhớ hai pha.",
     "1 M9K/instance; tổng 3 M9K (\\texttt{u\_b0/b1} = 8,192 b, \\texttt{u\_b2} = 6,144 b sau tối ưu 3 bit thừa).",
     "0/10 ca trực tiếp (gián tiếp qua 1,946 ảnh và smoke synth)."),
    ("mem_t1", "rtl/mem_t1.v",
     "RAM kích hoạt M9K Simple Dual-Port $4096\\times 6$-bit có registered read, chuyên lưu trữ tensor \\texttt{T1 = out\_L1} ($16\\times 16\\times 16$) giữa Pha 1 và Pha 2.",
     "3 M9K (24,576 bits).",
     "0/10 ca trực tiếp (gián tiếp qua \\texttt{tb\_phase1/2/regress})."),
    ("weight_rom", "rtl/weight_rom.v",
     "ROM trọng số 2,529 từ $\\times$ 32-bit (8 mã 4-bit/từ) được tách đôi thành \\texttt{lo\_mem[0:2047]} (8 M9K) và \\texttt{hi\_mem[0:511]} (2 M9K) nhằm giảm từ 16 xuống đúng 10 M9K. Thanh ghi \\texttt{sel\_q} đồng bộ trễ đọc 1 chu kỳ.",
     "10 M9K (81,920 bits); 1 LC + 1 Reg cho \\texttt{sel\_q}.",
     "0/10 ca trực tiếp (cross-check bằng \\texttt{pack\_rom.py} và 1,946 ảnh)."),
    ("bn_rom", "rtl/bn_rom.v",
     "Bảng tra tham số BatchNorm gấp cho 107 kênh (\\texttt{M}: 16-bit có dấu, \\texttt{Bq}: 30-bit có dấu). Cả 10 mảng đều gắn thuộc tính \\texttt{(* ramstyle = \"logic\" *)} để tiết kiệm M9K.",
     "541 Logic Cells, 0 Register, 0 M9K.",
     "0/11 ca trực tiếp (gián tiếp qua 1,946 ảnh)."),
    ("addr_gen", "rtl/addr_gen.v",
     "Khối tổ hợp tính địa chỉ nguồn và cờ \\texttt{in\_bounds} cho một tap $3\\times 3$ theo layout tuyến tính. \\textbf{Lưu ý:} Module này còn trong \\texttt{rtl/} nhưng \\textbf{không được instantiate} trong thiết kế cuối cùng vì \\texttt{conv\_layer.v} tính trực tiếp địa chỉ ring buffer.",
     "Không instantiate (0 LC trong netlist cuối).",
     "0/15 ca; chưa có coverage (cần waiver hoặc loại bỏ)."),
]


def gen_catalog():
    emap = get_entity_metrics()
    out = []
    out.append("\\chapter{Đặc tả Kỹ thuật Toàn diện 18 Khối RTL (và Wrapper Tổng hợp)}")
    out.append("\\label{ch:rtl_catalog}")
    out.append("")
    out.append("Chương này đóng vai trò \\textbf{sổ tay tham chiếu thiết kế} (\\textit{hardware reference manual}) cho toàn bộ 18 module RTL trong \\texttt{person\\_cnn\\_accelarator/rtl/} cùng lớp bọc tổng hợp \\texttt{person\\_cnn\\_top\_synth.v}. Mọi bảng cổng I/O và tham số đều được trích xuất tự động trực tiếp từ mã nguồn Verilog để đảm bảo chính xác tuyệt đối 100\\%, đi kèm số liệu tài nguyên và công suất đo từ Quartus Prime (bản Dec 13/Dec 12) cùng tình trạng kiểm chứng hiện hành.")
    out.append("")

    for idx, (mod, relpath, desc, storage, vstat) in enumerate(MODULES, 1):
        fullp = os.path.join(PCA, relpath)
        mname, params, ports = parse_ports(fullp)
        out.append(f"\\section{{Module \\texttt{{{tex_esc(mod)}}}}}")
        out.append(f"\\label{{sec:mod_{mod}}}")
        out.append(f"\\textbf{{Tệp nguồn:}} \\texttt{{person\\_cnn\\_accelarator/{tex_esc(relpath)}}} \\hfill \\textbf{{Số cổng:}} {len(ports)}")
        out.append("")
        out.append(desc)
        out.append("")
        # Metrics mini-table
        em = emap.get(mod)
        out.append("\\begin{center}\\small")
        out.append("\\begin{tabular}{@{}l l l l l l@{}}")
        out.append("\\toprule")
        out.append("\\textbf{Logic Cells} & \\textbf{Registers} & \\textbf{Mem Bits} & \\textbf{M9K} & \\textbf{DSP9} & \\textbf{Công suất (PowerPlay)} \\\\")
        out.append("\\midrule")
        if em:
            lc, reg, mem, m9k, dsp, pw = em
            out.append(f"{tex_esc(lc)} & {tex_esc(reg)} & {mem} & {m9k} & {dsp} & {tex_esc(pw)} \\\\")
        else:
            out.append("N/A & N/A & N/A & N/A & N/A & N/A \\\\")
        out.append("\\bottomrule")
        out.append("\\end{tabular}")
        out.append("\\end{center}")
        out.append(f"\\noindent\\textbf{{Lưu trữ / FSM:}} {storage}\\\\")
        out.append(f"\\textbf{{Trạng thái kiểm chứng:}} {vstat}")
        out.append("")

        if params:
            out.append("\\noindent\\textbf{Tham số (Parameters):}")
            out.append("\\begin{itemize}")
            for pdecl, pcmt in params:
                cstr = f" --- {tex_esc(pcmt)}" if pcmt else ""
                out.append(f"  \\item \\texttt{{{tex_esc(pdecl)}}}{cstr}")
            out.append("\\end{itemize}")

        if ports:
            out.append("\\begin{longtable}{@{}l l l p{6.2cm}@{}}")
            out.append(f"\\caption{{Danh sách cổng giao tiếp của \\texttt{{{tex_esc(mod)}}}}}\\label{{tab:ports_{mod}}}\\\\")
            out.append("\\toprule")
            out.append("\\textbf{Tín hiệu} & \\textbf{Hướng} & \\textbf{Độ rộng / Kiểu} & \\textbf{Chức năng} \\\\")
            out.append("\\midrule\\endfirsthead")
            out.append("\\toprule")
            out.append("\\textbf{Tín hiệu} & \\textbf{Hướng} & \\textbf{Độ rộng / Kiểu} & \\textbf{Chức năng} \\\\")
            out.append("\\midrule\\endhead")
            out.append("\\bottomrule\\endlastfoot")
            for nm, dr, kd, wd, cmt in ports:
                cmt_t = tex_esc(cmt) if cmt else default_port_desc(mod, nm)
                out.append(f"\\texttt{{{tex_esc(nm)}}} & {dr} & \\texttt{{{tex_esc(wd)}}} {kd} & {cmt_t} \\\\")
            out.append("\\end{longtable}")
        out.append("")

    with open(os.path.join(OUT, "ch08_rtl_module_catalog.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote ch08_rtl_module_catalog.tex ({len(MODULES)} modules)")


def default_port_desc(mod, nm):
    # Module-specific overrides to eliminate cross-module name collisions
    mod_d = {
        ("pool_unit", "a"): "Đầu vào 0 (6-bit không dấu) của cửa sổ Max Pooling $2\\times 2$.",
        ("pool_unit", "b"): "Đầu vào 1 (6-bit không dấu) của cửa sổ Max Pooling $2\\times 2$.",
        ("pool_unit", "c"): "Đầu vào 2 (6-bit không dấu) của cửa sổ Max Pooling $2\\times 2$.",
        ("pool_unit", "d"): "Đầu vào 3 (6-bit không dấu) của cửa sổ Max Pooling $2\\times 2$.",
        ("pool_unit", "y"): "Kết quả cực đại $2\\times 2$ (6-bit không dấu).",
        ("bn_rom", "c"): "Chỉ số kênh đầu ra cần tra cặp tham số $(M, B_q)$ (0..31).",
        ("weight_rom", "addr"): "Địa chỉ đọc ROM trọng số (12-bit; hợp lệ 0..2528 ở v1, 0..2492 ở v2).",
        ("mem_bank6", "addr"): "Địa chỉ ghi đồng bộ (10-bit; tách riêng với địa chỉ đọc \\texttt{rd\\_addr}).",
        ("mem_t1", "addr"): "Địa chỉ ghi đồng bộ (12-bit; tách riêng với địa chỉ đọc \\texttt{rd\\_addr}).",
        ("addr_gen", "y"): "Tọa độ hàng (row) của điểm ảnh đầu ra (0..63).",
        ("addr_gen", "x"): "Tọa độ cột (column) của điểm ảnh đầu ra (0..63).",
        ("addr_gen", "hw"): "Kích thước không gian vuông $H=W$ của feature map nguồn.",
        ("addr_gen", "ky"): "Chỉ số hàng tương đối trong cửa sổ kernel $3\\times 3$ (0..2).",
        ("addr_gen", "kx"): "Chỉ số cột tương đối trong cửa sổ kernel $3\\times 3$ (0..2).",
        ("addr_gen", "cin"): "Chỉ số kênh đầu vào (0..31).",
        ("addr_gen", "src_img"): "Cờ chọn nguồn ảnh gốc $64\\times 64$ ở tầng L0.",
        ("addr_gen", "in_bounds"): "Cờ hợp lệ (1 nếu $(i_y, i_x)$ nằm trong biên feature map; 0 nếu đệm biên 0).",
        ("addr_gen", "addr"): "Địa chỉ đọc nguồn tuyến tính 12-bit (không dùng để ghi).",
        ("pe_lane", "x"): "Giá trị pixel/activation đầu vào (6-bit không dấu).",
        ("pe_array", "x"): "Giá trị pixel/activation đầu vào broadcast cho 8 lane (6-bit không dấu).",
    }
    if (mod, nm) in mod_d:
        return mod_d[(mod, nm)]
    d = {
        "clk": "Xung nhịp hệ thống (50 MHz trên board).",
        "rst_n": "Reset đồng bộ tích cực mức thấp (mức 0).",
        "start": "Xung khởi động 1 chu kỳ.",
        "busy": "Báo hiệu khối đang bận xử lý.",
        "done": "Xung báo hoàn tất tác vụ.",
        "we": "Cho phép ghi RAM đồng bộ.",
        "addr": "Địa chỉ ghi / địa chỉ chung.",
        "rd_addr": "Địa chỉ đọc đồng bộ.",
        "din": "Dữ liệu ghi vào.",
        "dout": "Dữ liệu đọc ra (đã đăng ký 1 chu kỳ).",
        "layer": "Chỉ số tầng CNN hiện tại (0..4).",
        "row": "Chỉ số hàng conv đang xử lý (0..63).",
        "cfg_cin": "Số kênh đầu vào của tầng hiện tại.",
        "cfg_cout": "Số kênh đầu ra giữ lại của tầng.",
        "cfg_hw": "Kích thước không gian vuông $H=W$.",
        "cfg_groups": "Số nhóm 8-lane của tầng.",
        "cfg_pool": "Cờ bật/tắt Max Pooling $2\\times 2$.",
        "spi_sck": "Chân xung nhịp SPI từ master (bất đồng bộ).",
        "spi_mosi": "Chân dữ liệu SPI từ master vào FPGA.",
        "spi_cs": "Chân chọn chip dùng chung tích cực thấp.",
        "spi_miso": "Chân dữ liệu readback từ FPGA về master.",
        "spi_busy": "Cờ bận đã đăng ký báo cho SPI master.",
        "spi_result_ready": "Cờ mức cao khi gói 48-bit sẵn sàng đọc.",
        "people": "Kết quả phân loại nhị phân ($D > 2688$).",
        "clear": "Xóa đồng bộ cả 8 thanh ghi tích lũy.",
        "en": "Cho phép cập nhật tích lũy ở chu kỳ hiện tại.",
        "codes": "Từ 32-bit chứa 8 mã trọng số 4-bit.",
        "code": "Mã trọng số power-of-2 4-bit \\texttt{[s e2 e1 e0]}.",
        "x": "Giá trị pixel/activation đầu vào (6-bit).",
        "acc_flat": "Vector phẳng 192-bit gồm 8 bộ tích lũy 24-bit.",
        "acc_in": "Giá trị tích lũy trước đó (24-bit có dấu).",
        "acc_out": "Giá trị tích lũy sau khi cộng tích (24-bit wrap).",
        "acc": "Giá trị tích lũy đầu vào (24-bit có dấu).",
        "m": "Hệ số nhân BatchNorm gấp (16-bit có dấu).",
        "bq": "Độ lệch BatchNorm gấp + làm tròn (30-bit có dấu).",
        "sh": "Số bit dịch phải số học (19..23).",
        "q": "Activation đầu ra sau ReLU/clamp (6-bit).",
        "a": "Đầu vào 0 của cửa sổ pooling $2\\times 2$.",
        "b": "Đầu vào 1 của cửa sổ pooling $2\\times 2$.",
        "c": "Chỉ số kênh hoặc đầu vào 2 của pooling.",
        "d": "Đầu vào 3 của cửa sổ pooling $2\\times 2$.",
        "y": "Kết quả cực đại $2\\times 2$ (6-bit) hoặc tọa độ hàng.",
        "run": "Mức cao giữ \\texttt{job\\_sched} hoạt động trong \\texttt{T\_RUN}.",
        "job_done": "Xung hoàn tất 1 hàng từ \\texttt{conv\\_layer}.",
        "fc_done": "Xung hoàn tất từ \\texttt{gap\\_fc}.",
        "job_valid": "Xung khởi chạy 1 job mới.",
        "job_layer": "Tầng của job được phát (0..4).",
        "job_row": "Chỉ số hàng của job được phát.",
        "fc_start": "Xung bắt đầu tính FC sau khi xong L4.",
        "all_done": "Báo hoàn tất toàn bộ CNN và FC.",
        "s_c": "Chỉ số kênh GAP cần đọc (0..28).",
        "s_data": "Tổng không gian $S[c]$ (16-bit không dấu).",
        "s_rd_c": "Chỉ số kênh đọc mảng \\texttt{S[0:28]}.",
        "s_rd_data": "Dữ liệu \\texttt{S[s\\_rd\\_c]} xuất ra.",
        "acc_fc0": "Điểm lớp 0 (\\texttt{no\\_person}, 32-bit có dấu).",
        "acc_fc1": "Điểm lớp 1 (\\texttt{person}, 32-bit có dấu).",
        "D": "Hiệu điểm \\texttt{acc\\_fc1 - acc\\_fc0} (32-bit có dấu).",
        "running": "Cờ báo \\texttt{gap\\_fc} đang thực thi.",
        "cin": "Số kênh đầu vào cấu hình tầng.",
        "cout": "Số kênh đầu ra cấu hình tầng.",
        "hw": "Kích thước không gian vuông $H=W$.",
        "groups": "Số nhóm 8-lane của tầng.",
        "pool": "Cờ bật pooling $2\\times 2$.",
        "src_addr": "Địa chỉ đọc nguồn gửi tới bộ nhớ.",
        "src_bank": "Chọn bank đọc (0=b0, 1=b1, 2=b2, 3=T1).",
        "src_nib": "Chọn nibble thấp/cao khi L0 đọc ảnh 4-bit.",
        "src_word": "Từ dữ liệu 9-bit đọc về (trễ 1 chu kỳ).",
        "src_bank_d": "Chỉ số bank đọc trễ 1 chu kỳ để mux.",
        "dst_rd_en": "Bật đọc prefetch pool hàng chẵn.",
        "dst_rd_addr": "Địa chỉ đọc prefetch pool.",
        "dst_rd_bank": "Chọn bank đọc prefetch pool.",
        "dst_rd_data": "Dữ liệu 6-bit đọc prefetch về.",
        "dst_we": "Cho phép ghi feature map đích.",
        "dst_addr": "Địa chỉ ghi feature map đích.",
        "dst_bank": "Chọn bank ghi đích.",
        "dst_data": "Giá trị activation 6-bit ghi xuống RAM.",
        "accept": "Cờ top cho phép nhận khung ảnh mới.",
        "input_first": "Xung bắt đầu khung ảnh mới / restart.",
        "input_last": "Xung pixel cuối cùng (63,63).",
        "pixel_valid": "Xung dữ liệu pixel hợp lệ.",
        "pixel": "Giá trị pixel xám 4-bit (0..15).",
        "pos_x": "Tọa độ cột pixel (0..63).",
        "pos_y": "Tọa độ hàng pixel (0..63).",
        "frame_ready": "Mức cao báo đã ghi xong đủ khung ảnh.",
        "rd_word": "Từ 9-bit đọc về phục vụ RMW.",
        "rd_bank": "Chọn bank đọc RMW (0=b0, 1=b1).",
        "we0": "Ghi ngân hàng ảnh \\texttt{u\_b0}.",
        "we1": "Ghi ngân hàng ảnh \\texttt{u\_b1}.",
        "wr_addr": "Địa chỉ ghi RMW (10-bit).",
        "wr_data": "Từ dữ liệu 9-bit sau khi gộp pixel.",
        "pa": "Đầu vào 0 khối pool trong wrapper kiểm thử.",
        "pb": "Đầu vào 1 khối pool trong wrapper kiểm thử.",
        "pc": "Đầu vào 2 khối pool trong wrapper kiểm thử.",
        "pd": "Đầu vào 3 khối pool trong wrapper kiểm thử.",
        "py": "Đầu ra cực đại $2\\times 2$ trong wrapper kiểm thử.",
    }
    if nm.startswith("dbg_"):
        return "Tín hiệu quan sát kiểm thử (debug tap; tied off khi tổng hợp)."
    return d.get(nm, "Tín hiệu nội bộ / giao tiếp.")


def gen_appendices():
    # Appendix B: RTL listings
    b = [
        "\\chapter{Mã nguồn RTL Cốt lõi của \\texttt{person\\_cnn\\_accelarator}}",
        "\\label{app:rtl}",
        "Phụ lục này đính kèm toàn văn mã nguồn Verilog của các module trọng yếu và tệp ràng buộc thời gian \\texttt{person\\_cnn.sdc}, được nạp trực tiếp từ kho mã nguồn bằng \\texttt{\\textbackslash VerbatimInput} để bảo đảm trung thực tuyệt đối từng ký tự.",
        "",
    ]
    rtl_list = [
        ("pe_lane.v", "../person_cnn_accelarator/rtl/pe_lane.v"),
        ("pe_array.v", "../person_cnn_accelarator/rtl/pe_array.v"),
        ("requant.v", "../person_cnn_accelarator/rtl/requant.v"),
        ("pool_unit.v", "../person_cnn_accelarator/rtl/pool_unit.v"),
        ("layer_cfg.v", "../person_cnn_accelarator/rtl/layer_cfg.v"),
        ("mem_bank6.v", "../person_cnn_accelarator/rtl/mem_bank6.v"),
        ("mem_t1.v", "../person_cnn_accelarator/rtl/mem_t1.v"),
        ("weight_rom.v", "../person_cnn_accelarator/rtl/weight_rom.v"),
        ("bn_rom.v", "../person_cnn_accelarator/rtl/bn_rom.v"),
        ("gap_fc.v", "../person_cnn_accelarator/rtl/gap_fc.v"),
        ("job_sched.v", "../person_cnn_accelarator/rtl/job_sched.v"),
        ("rx_buffer.v", "../person_cnn_accelarator/rtl/rx_buffer.v"),
        ("spi_collector_oversample.v", "../person_cnn_accelarator/rtl/spi_collector_oversample.v"),
        ("spi_result_sender.v", "../person_cnn_accelarator/rtl/spi_result_sender.v"),
        ("person_cnn_top.v", "../person_cnn_accelarator/rtl/person_cnn_top.v"),
        ("conv_layer.v", "../person_cnn_accelarator/rtl/conv_layer.v"),
        ("person_cnn_top_synth.v", "../person_cnn_accelarator/synthesis_ready/person_cnn_top_synth.v"),
        ("person_cnn.sdc", "../person_cnn_accelarator/constraints/person_cnn.sdc"),
    ]
    for title, path in rtl_list:
        b.append(f"\\section{{\\texttt{{{tex_esc(title)}}}}}")
        b.append(f"\\VerbatimInput[fontsize=\\tiny]{{{path}}}")
        b.append("")
    with open(os.path.join(OUT, "appB_rtl_listings.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(b) + "\n")

    # Appendix C: SW & Protocol listings
    c = [
        "\\chapter{Mã nguồn Phần mềm, Đóng gói ROM và Giao thức ESP32 / FT232H}",
        "\\label{app:sw}",
        "Phụ lục này đính kèm các tệp mã nguồn tham chiếu quan trọng cho mô hình golden, đóng gói ROM trọng số, giao thức C thuần dùng chung cho ESP32 và cầu nối FT232H MPSSE SPI.",
        "",
        "\\section{Đóng gói ROM 32-bit: \\texttt{scripts/pack\\_rom.py}}",
        "\\VerbatimInput[fontsize=\\tiny]{../person_cnn_accelarator/scripts/pack_rom.py}",
        "",
        "\\section{Giao thức SPI C thuần: \\texttt{esp32\\_cnn\\_spi/main/cnn\\_proto.h}}",
        "\\VerbatimInput[fontsize=\\tiny]{../person_cnn_accelarator/hardware_test/esp32_cnn_spi/main/cnn_proto.h}",
        "",
        "\\section{Cầu nối Webcam -- FT232H MPSSE SPI: \\texttt{hardware\\_test/ft232h\\_person\\_cnn.py}}",
        "\\VerbatimInput[fontsize=\\tiny]{../person_cnn_accelarator/hardware_test/ft232h_person_cnn.py}",
        "",
        "\\section{Tham chiếu C cho Bambu HLS: \\texttt{bambu\\_test/cnn.c}}",
        "\\VerbatimInput[fontsize=\\tiny]{../bambu_test/cnn.c}",
        "",
    ]
    with open(os.path.join(OUT, "appC_sw_listings.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(c) + "\n")
    print("Wrote appB_rtl_listings.tex and appC_sw_listings.tex")


if __name__ == "__main__":
    gen_catalog()
