`timescale 1ns/1ps
// 1024 x 9-bit M9K bank with registered read (1 read + 1 write port).
// Phase 1: banks 0/1 hold the packed 4-bit image (2 pixels/word), bank 2 the L0 ring.
// Phase 2: banks 0/1 hold the L2 ring, bank 2 the L3 ring.
module mem_bank6 (
    input  wire        clk,
    input  wire        we,
    input  wire [9:0]  addr,
    input  wire [8:0]  din,
    input  wire [9:0]  rd_addr,
    output wire [8:0]  dout
);
    (* ramstyle = "M9K" *) reg [8:0] mem [0:1023];
    reg [8:0] dout_r;
    always @(posedge clk) begin
        dout_r <= mem[rd_addr];
        if (we) mem[addr] <= din;
    end
    assign dout = dout_r;
endmodule
