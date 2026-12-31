#!/usr/bin/env python3
"""Generate Chapter 10: Complete summary, test-cases, corner cases & waveform guide for all 18 VPlans."""
import glob
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VP_DIR = os.path.join(ROOT, "person_cnn_accelarator", "doc", "vplan")
OUT = os.path.join(ROOT, "report", "chapters", "ch10_vplans_matrix.tex")


def tex_esc(s):
    s = str(s).strip()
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
          .replace("×", "$\\times$")
          .replace("≤", "$\\le$")
          .replace("≥", "$\\ge$")
          .replace("≠", "$\\neq$")
          .replace("±", "$\\pm$")
          .replace("—", "---")
          .replace("–", "--"))
    return s


def parse_md_table(text):
    rows = []
    for line in text.splitlines():
        l = line.strip()
        if not l.startswith("|"):
            continue
        if re.match(r"^\|\s*[-:]+", l):
            continue
        cols = [c.strip() for c in l.strip("|").split("|")]
        rows.append(cols)
    return rows


def main():
    files = sorted(glob.glob(os.path.join(VP_DIR, "*_vplan.md")))
    out = [
        "\\chapter{Tổng hợp Kế hoạch Kiểm chứng (VPlan) cho 18 Khối RTL}",
        "\\label{ch:vplans}",
        "",
        "Nhờ kiến trúc mô-đun hóa của \\texttt{person\\_cnn\\_accelarator}, mỗi khối trong 18 khối RTL đều sở hữu một kế hoạch kiểm chứng (\\textit{Verification Plan}) riêng tại \\texttt{person\\_cnn\\_accelarator/doc/vplan/*\\_vplan.md} theo đúng cấu trúc 8 mục thống nhất: cấu trúc khối, bảng đầu vào, bảng đầu ra, testbench \\& hàm trợ giúp, danh sách ca kiểm thử (phân biệt rõ \\texttt{implemented} và \\texttt{planned}), các trường hợp góc (\\textit{corner cases}), cách xuất waveform (\\texttt{+WAVE}/\\texttt{+WAVEFILE}), và tiêu chí hoàn thành.",
        "",
        "\\section{Bức tranh tổng thể độ bao phủ VPlan}",
        "Bảng~\\ref{tab:vplan_summary} và Hình~\\ref{fig:vplan_chart} tổng hợp số lượng ca kiểm thử \\IMPL\\ so với \\PLAN\\ được trích xuất trực tiếp từ mục 5 của cả 18 tệp VPlan. Trong tổng số \\textbf{261 ca kiểm thử} được liệt kê, hiện có \\textbf{69 ca đã triển khai (26.4\\%)} tập trung chủ yếu ở \\texttt{person\\_cnn\\_top} (20/24), \\texttt{spi\\_collector\\_oversample} (14/21), \\texttt{spi\\_result\\_sender} (14/21) và \\texttt{rx\\_buffer} (7/12).",
        "",
        "\\input{chapters/data_vplan_table}",
        "",
        "\\begin{figure}[htbp]",
        "\\centering",
        "\\begin{tikzpicture}",
        "\\begin{axis}[",
        "  xbar stacked, width=0.92\\textwidth, height=10.5cm,",
        "  bar width=8pt,",
        "  symbolic y coords={addrgen,bnrom,weightrom,memt1,membank6,layercfg,jobsched,gapfc,pearray,requantpooltop,pelane,poolunit,requant,convlayer,rxbuffer,spiresultsender,spicollectoroversample,personcnntop},",
        "  yticklabels={addr\\_gen,bn\\_rom,weight\\_rom,mem\\_t1,mem\\_bank6,layer\\_cfg,job\\_sched,gap\\_fc,pe\\_array,requant\\_pool\\_top,pe\\_lane,pool\\_unit,requant,conv\\_layer,rx\\_buffer,spi\\_result\\_sender,spi\\_collector\\_oversample,person\\_cnn\\_top},",
        "  ytick=data,",
        "  yticklabel style={font=\\ttfamily\\tiny, text width=3.6cm, align=right},",
        "  xmin=0, xmax=28,",
        "  xlabel={Số lượng ca kiểm thử (Test Cases)},",
        "  legend pos=south east,",
        "  legend style={font=\\sffamily\\footnotesize, draw=rulegray, fill=white},",
        "  grid=major, grid style={dashed, rulegray!70},",
        "  title={So sánh số ca kiểm thử \\texttt{implemented} vs \\texttt{planned} trên 18 khối RTL}",
        "]",
        "  \\addplot[fill=teal!80, draw=teal!95!black] table[x=impl, y=block] {data/vplan_counts.dat};",
        "  \\addlegendentry{Implemented (69 ca)}",
        "  \\addplot[fill=amber!55, draw=amber!85!black] table[x=plan, y=block] {data/vplan_counts.dat};",
        "  \\addlegendentry{Planned (192 ca)}",
        "\\end{axis}",
        "\\end{tikzpicture}",
        "\\caption{Phân bố ca kiểm thử đã triển khai và hoạch định mở rộng của toàn bộ 18 khối RTL trong \\texttt{doc/vplan/}.}",
        "\\label{fig:vplan_chart}",
        "\\end{figure}",
        "",
        "\\section{Ma trận ca kiểm thử, trường hợp góc và waveform theo từng khối}",
        "Các mục dưới đây trích xuất đầy đủ danh sách ca kiểm thử (Mục 5), các trường hợp góc cần bao phủ (Mục 6), hướng dẫn xuất waveform (Mục 7) và tiêu chí hoàn thành (Mục 8) từ cả 18 tệp VPlan.",
        "",
    ]

    for vp in files:
        mod = os.path.basename(vp).replace("_vplan.md", "")
        with open(vp, encoding="utf-8", errors="replace") as f:
            txt = f.read()

        out.append(f"\\subsection{{VPlan: \\texttt{{{tex_esc(mod)}}}}}")
        # Section 5: Test cases
        m5 = re.search(r"## 5\..*?\n(.*?)(?=\n## 6\.|\Z)", txt, re.S)
        if m5:
            rows = parse_md_table(m5.group(1))
            if len(rows) > 1:
                data_rows = rows[1:]
                out.append("\\begin{longtable}{@{}l c p{5.0cm} p{5.5cm}@{}}")
                out.append(f"\\caption{{Danh sách ca kiểm thử cho \\texttt{{{tex_esc(mod)}}}}}\\label{{tab:vp_{mod}}}\\\\")
                out.append("\\toprule")
                out.append("\\textbf{ID} & \\textbf{Trạng thái} & \\textbf{Kích thích (Stimulus)} & \\textbf{Kết quả kỳ vọng} \\\\")
                out.append("\\midrule\\endfirsthead")
                out.append("\\toprule")
                out.append("\\textbf{ID} & \\textbf{Trạng thái} & \\textbf{Kích thích (Stimulus)} & \\textbf{Kết quả kỳ vọng} \\\\")
                out.append("\\midrule\\endhead")
                out.append("\\bottomrule\\endlastfoot")
                for r in data_rows:
                    if len(r) < 4:
                        continue
                    tc_id = tex_esc(r[0])[:18]
                    st_raw = r[1].strip("` ").lower()
                    if "impl" in st_raw:
                        st = "\\IMPL"
                    elif "plan" in st_raw:
                        st = "\\PLAN"
                    else:
                        st = tex_esc(r[1])[:14]
                    stim = tex_esc(r[2])
                    exp = tex_esc(r[3])
                    out.append(f"\\texttt{{{tc_id}}} & {st} & {stim} & {exp} \\\\")
                out.append("\\end{longtable}")

        # Section 6: Corner cases
        m6 = re.search(r"## 6\..*?\n(.*?)(?=\n## 7\.|\Z)", txt, re.S)
        if m6:
            c_bullets = [l.strip("-* ").strip() for l in m6.group(1).splitlines() if l.strip().startswith(("-", "*"))]
            if c_bullets:
                out.append("{\\footnotesize\\textbf{Trường hợp góc (Corner cases):}}")
                out.append("\\begin{itemize}\\footnotesize")
                for b in c_bullets[:8]:
                    out.append(f"  \\item {tex_esc(b[:300])}")
                out.append("\\end{itemize}")

        # Section 7: Waveform commands (extract code block if any)
        m7 = re.search(r"## 7\..*?\n(.*?)(?=\n## 8\.|\Z)", txt, re.S)
        if m7:
            code_m = re.search(r"```(?:sh|bash)?\n(.*?)```", m7.group(1), re.S)
            if code_m:
                cmds = code_m.group(1).strip()
                out.append("{\\footnotesize\\textbf{Lệnh xuất waveform (\\texttt{+WAVE}):}}")
                out.append("\\begin{Verbatim}[fontsize=\\tiny, numbers=none]")
                out.append(cmds)
                out.append("\\end{Verbatim}")

        # Section 8: Coverage status & exit criteria
        m8 = re.search(r"## 8\..*?\n(.*?)(?=\Z)", txt, re.S)
        if m8:
            bullets = [l.strip("-* ").strip() for l in m8.group(1).splitlines() if l.strip().startswith(("-", "*"))]
            if bullets:
                out.append("{\\footnotesize\\textbf{Tóm tắt bao phủ \\& tiêu chí thoát:}}")
                out.append("\\begin{itemize}\\footnotesize")
                for b in bullets[:6]:
                    out.append(f"  \\item {tex_esc(b[:280])}")
                out.append("\\end{itemize}")
        out.append("")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"Wrote {OUT} ({len(files)} VPlans)")


if __name__ == "__main__":
    main()
