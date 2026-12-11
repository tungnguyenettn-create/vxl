`timescale 1ns/1ps
// Network layer constants for the pruned 8p-16p-24-32p-32 model.
module layer_cfg (
    input  wire [2:0] layer,
    output reg  [5:0] cin,
    output reg  [5:0] cout,
    output reg  [6:0] hw,
    output reg  [2:0] groups,
    output reg        pool
);
    always @* begin
        case (layer)
            3'd0: begin cin = 6'd1;  cout = 6'd8;  hw = 7'd64; groups = 3'd1; pool = 1'b1; end
            3'd1: begin cin = 6'd8;  cout = 6'd16; hw = 7'd32; groups = 3'd2; pool = 1'b1; end
            3'd2: begin cin = 6'd16; cout = 6'd23; hw = 7'd16; groups = 3'd3; pool = 1'b0; end
            3'd3: begin cin = 6'd23; cout = 6'd31; hw = 7'd16; groups = 3'd4; pool = 1'b1; end
            default: begin cin = 6'd31; cout = 6'd29; hw = 7'd8; groups = 3'd4; pool = 1'b0; end
        endcase
    end
endmodule
