`timescale 1ns/1ps
// Test wrapper: exposes requant and pool_unit for the level-2 testbench.
module requant_pool_top (
    input  wire signed [23:0] acc,
    input  wire signed [15:0] m,
    input  wire signed [29:0] bq,
    input  wire [4:0]  sh,
    output wire [5:0]  q,
    input  wire [5:0]  pa,
    input  wire [5:0]  pb,
    input  wire [5:0]  pc,
    input  wire [5:0]  pd,
    output wire [5:0]  py
);
    requant u_requant (.acc(acc), .m(m), .bq(bq), .sh(sh), .q(q));
    pool_unit u_pool (.a(pa), .b(pb), .c(pc), .d(pd), .y(py));
endmodule
