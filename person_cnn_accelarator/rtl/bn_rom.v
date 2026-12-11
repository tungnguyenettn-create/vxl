`timescale 1ns/1ps
// Per-channel folded BatchNorm parameters (small, forced into logic).
module bn_rom (
    input  wire [2:0]  layer,
    input  wire [4:0]  c,
    output reg  signed [15:0] m,
    output reg  signed [29:0] bq
);
    (* ramstyle = "logic" *) reg signed [15:0] M0 [0:31];
    (* ramstyle = "logic" *) reg signed [15:0] M1 [0:31];
    (* ramstyle = "logic" *) reg signed [15:0] M2 [0:31];
    (* ramstyle = "logic" *) reg signed [15:0] M3 [0:31];
    (* ramstyle = "logic" *) reg signed [15:0] M4 [0:31];
    (* ramstyle = "logic" *) reg signed [29:0] B0 [0:31];
    (* ramstyle = "logic" *) reg signed [29:0] B1 [0:31];
    (* ramstyle = "logic" *) reg signed [29:0] B2 [0:31];
    (* ramstyle = "logic" *) reg signed [29:0] B3 [0:31];
    (* ramstyle = "logic" *) reg signed [29:0] B4 [0:31];
    initial begin
        $readmemh("weight_mem/bn_M_L0.mem", M0);
        $readmemh("weight_mem/bn_M_L1.mem", M1);
        $readmemh("weight_mem/bn_M_L2.mem", M2);
        $readmemh("weight_mem/bn_M_L3.mem", M3);
        $readmemh("weight_mem/bn_M_L4.mem", M4);
        $readmemh("weight_mem/bn_B_L0.mem", B0);
        $readmemh("weight_mem/bn_B_L1.mem", B1);
        $readmemh("weight_mem/bn_B_L2.mem", B2);
        $readmemh("weight_mem/bn_B_L3.mem", B3);
        $readmemh("weight_mem/bn_B_L4.mem", B4);
    end
    always @* begin
        case (layer)
            3'd0: begin m = M0[c]; bq = B0[c]; end
            3'd1: begin m = M1[c]; bq = B1[c]; end
            3'd2: begin m = M2[c]; bq = B2[c]; end
            3'd3: begin m = M3[c]; bq = B3[c]; end
            default: begin m = M4[c]; bq = B4[c]; end
        endcase
    end
endmodule
