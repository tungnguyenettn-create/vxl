`timescale 1ns/1ps
// Eight power-of-two MAC lanes with 24-bit wrapping accumulators.
module pe_array (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clear,
    input  wire        en,
    input  wire [31:0] codes,
    input  wire [5:0]  x,
    output wire [191:0] acc_flat
);
    reg signed [23:0] acc [0:7];
    genvar i;
    generate
        for (i = 0; i < 8; i = i + 1) begin : lanes
            wire signed [23:0] next;
            pe_lane u_pe (.code(codes[4*i +: 4]), .x(x), .acc_in(acc[i]), .acc_out(next));
            always @(posedge clk or negedge rst_n) begin
                if (!rst_n)            acc[i] <= 24'sd0;
                else if (clear)        acc[i] <= 24'sd0;
                else if (en)           acc[i] <= next;
            end
            assign acc_flat[24*i +: 24] = acc[i];
        end
    endgenerate
endmodule
