`timescale 1ns/1ps
// 2x2 max pooling combinational helper.
module pool_unit (
    input  wire [5:0] a,
    input  wire [5:0] b,
    input  wire [5:0] c,
    input  wire [5:0] d,
    output wire [5:0] y
);
    wire [5:0] ab = (a > b) ? a : b;
    wire [5:0] cd = (c > d) ? c : d;
    assign y = (ab > cd) ? ab : cd;
endmodule
