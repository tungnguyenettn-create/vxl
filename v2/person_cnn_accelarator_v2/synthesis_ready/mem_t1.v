`timescale 1ns/1ps
// 4096 x 6-bit activation RAM (T1 = L1 pooled output) with registered read.
module mem_t1 (
    input  wire        clk,
    input  wire        we,
    input  wire [11:0] addr,
    input  wire [5:0]  din,
    input  wire [11:0] rd_addr,
    output wire [5:0]  dout
);
    (* ramstyle = "M9K" *) reg [5:0] mem [0:4095];
    reg [5:0] dout_r;
    always @(posedge clk) begin
        dout_r <= mem[rd_addr];
        if (we) mem[addr] <= din;
    end
    assign dout = dout_r;
endmodule
