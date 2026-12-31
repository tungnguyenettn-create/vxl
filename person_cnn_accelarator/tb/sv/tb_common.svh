// Shared helpers for the iverilog testbenches (port of tb/tb_common.h).
// Include inside a testbench module, after the DUT instance.

`ifndef TB_COMMON_SVH
`define TB_COMMON_SVH

// ------------------------------------------------------------------ layer dims
function integer L_C(input integer L);
    case (L)
        0: L_C = 8;  1: L_C = 16; 2: L_C = 23;
        3: L_C = 31; default: L_C = 29;
    endcase
endfunction
function integer L_H(input integer L);
    case (L)
        0: L_H = 64; 1: L_H = 32; 2: L_H = 16;
        3: L_H = 16; default: L_H = 8;
    endcase
endfunction
function integer L_W(input integer L);
    L_W = L_H(L);
endfunction
function integer L_OH(input integer L);
    L_OH = (L_POOL(L) != 0) ? (L_H(L) / 2) : L_H(L);
endfunction
function integer L_OW(input integer L);
    L_OW = L_OH(L);
endfunction
function integer L_POOL(input integer L);
    L_POOL = (L == 0 || L == 1 || L == 3) ? 1 : 0;
endfunction

// Flat golden-store layout.
function integer ACC_BASE(input integer L);
    case (L)
        0: ACC_BASE = 0;
        1: ACC_BASE = 32768;
        2: ACC_BASE = 49152;
        3: ACC_BASE = 55040;
        default: ACC_BASE = 62976;
    endcase
endfunction
function integer Q_BASE(input integer L);
    case (L)
        0: Q_BASE = 0;
        1: Q_BASE = 8192;
        2: Q_BASE = 12288;
        3: Q_BASE = 18176;
        default: Q_BASE = 20160;
    endcase
endfunction

// ------------------------------------------------------------------ CRC / packet
// CRC-4 over 24 payload bits, poly x^4+x+1, init 4'hF, MSB first.
function [3:0] crc4;
    input [23:0] pay;
    reg [3:0] c;
    reg msb;
    integer i;
    begin
        c = 4'hF;
        for (i = 23; i >= 0; i = i - 1) begin
            msb = c[3];
            c = (c << 1) & 4'hF;
            if (msb ^ pay[i]) c = c ^ 4'h3;
        end
        crc4 = c;
    end
endfunction

// CRC-8 over 40 payload bits, poly x^8+x^2+x+1, init 8'hFF, MSB first.
function [7:0] crc8;
    input [39:0] pay;
    reg [7:0] c;
    reg msb;
    integer i;
    begin
        c = 8'hFF;
        for (i = 39; i >= 0; i = i - 1) begin
            msb = c[7];
            c = (c << 1) & 8'hFF;
            if (msb ^ pay[i]) c = c ^ 8'h07;
        end
        crc8 = c;
    end
endfunction

function [31:0] mk_packet;
    input integer pixel;
    input integer x;
    input integer y;
    reg [23:0] pay;
    begin
        pay[23:16] = 8'h40 | {pixel[3:0], 2'b00} | 8'h02;
        pay[15:8]  = 8'hC0 | x[5:0];
        pay[7:0]   = {2'b00, y[5:0]};
        mk_packet  = {pay, 4'hA, crc4(pay)};
    end
endfunction

`endif
