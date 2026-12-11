`timescale 1ns/1ps
// acc*M + Bq in a 41-bit register with the RTL sign/overflow/clamp rule:
//   q = 0 if total < 0
//   q = 63 if any bit >= SH+6 set
//   q = (total >> SH) & 63 otherwise
module requant (
    input  wire signed [23:0] acc,
    input  wire signed [15:0] m,
    input  wire signed [29:0] bq,
    input  wire [4:0]  sh,
    output wire [5:0]  q
);
    wire [11:0]        acc_lo = acc[11:0];
    wire signed [11:0] acc_hi = acc[23:12];

    wire signed [28:0] p_lo = $signed({1'b0, acc_lo}) * m;   // 13x16
    wire signed [27:0] p_hi = acc_hi * m;                     // 12x16

    wire signed [30:0] lo10b = p_lo + $signed(bq);
    wire signed [40:0] p_hi_s = {{13{p_hi[27]}}, p_hi} <<< 12;
    wire signed [40:0] total = p_hi_s + {{10{lo10b[30]}}, lo10b};

    wire [40:0] mask = (41'd1 << ({1'b0, sh} + 6'd6)) - 41'd1;
    wire        ovf  = |(total & ~mask);
    wire        neg  = total[40];

    wire [40:0] coarse = ($signed(total) >>> (8 * sh[4:3])) & 41'h1FFF;
    wire [5:0]  q_raw  = (coarse >> sh[2:0]) & 6'h3F;

    assign q = neg ? 6'd0 : ovf ? 6'd63 : q_raw;
endmodule
