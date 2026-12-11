`timescale 1ns/1ps
// 2529 x 32-bit packed weight ROM, split into 2048 + 481 words so Quartus
// packs it into 10 M9K (8 + 2) instead of 16.  Registered read.
module weight_rom (
    input  wire        clk,
    input  wire [11:0] addr,
    output wire [31:0] dout
);
    (* romstyle = "M9K" *) reg [31:0] lo_mem [0:2047];
    (* romstyle = "M9K" *) reg [31:0] hi_mem [0:511];
    reg [31:0] lo_q, hi_q;
    reg        sel_q;
    initial begin
        $readmemh("rom_packed/w_packed_lo.mem", lo_mem);
        $readmemh("rom_packed/w_packed_hi.mem", hi_mem);
    end
    always @(posedge clk) begin
        lo_q  <= lo_mem[addr[10:0]];
        hi_q  <= hi_mem[addr[8:0]];
        sel_q <= addr[11];
    end
    assign dout = sel_q ? hi_q : lo_q;
endmodule
