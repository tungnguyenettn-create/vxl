`timescale 1ns/1ps
// One power-of-two weight lane.
//   code = {s, e2, e1, e0}; e==0 -> zero, else |w| = 2^(0-e) with 7 fractional bits,
//   product = +/- (x << (7-e)).  x is 4 bit for the input image, 6 bit elsewhere.
module pe_lane (
    input  wire [3:0]  code,
    input  wire [5:0]  x,
    input  wire signed [23:0] acc_in,
    output wire signed [23:0] acc_out
);
    wire        s   = code[3];
    wire [2:0]  e   = code[2:0];
    wire [5:0]  sh  = (e == 3'd0) ? 6'd0 : (6'd7 - {3'b0, e});
    wire [11:0] mag = {6'b0, x} << sh;                       // <= 63<<6 = 4032
    wire signed [12:0] prod = (e == 3'd0) ? 13'sd0 :
                              s ? -$signed({1'b0, mag}) : $signed({1'b0, mag});
    assign acc_out = acc_in + {{11{prod[12]}}, prod};
endmodule
