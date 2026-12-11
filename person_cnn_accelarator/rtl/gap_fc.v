`timescale 1ns/1ps
// GAP (sum only) + two-class FC + threshold.
// Products are registered before the 32-bit accumulation so the FC path is
// split into two 80 MHz stages.  29 products, 30 cycles.
module gap_fc (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    output wire [4:0]  s_c,
    input  wire [15:0] s_data,
    output wire signed [31:0] acc_fc0,
    output wire signed [31:0] acc_fc1,
    output wire signed [31:0] D,
    output wire        people,
    output wire        done,
    output wire        running
);
    localparam N = 29;
    localparam signed [31:0] T = 32'sd2688;

    (* ramstyle = "logic" *) reg [3:0] fcw [0:57];
    initial $readmemh("weight_mem/fc_w.mem", fcw);

    reg active, finished;
    reg [5:0] c;
    reg signed [31:0] a0, a1;
    reg signed [31:0] p0_r, p1_r;

    assign s_c = (c < N) ? c[4:0] : 5'd28;

    function signed [31:0] prod;
        input [15:0] sv;
        input [3:0]  code;
        reg [5:0] sh;
        reg [20:0] mag;
        begin
            sh  = (code[2:0] == 3'd0) ? 6'd0 : (6'd7 - {3'b0, code[2:0]});
            mag = {5'b0, sv} << sh;
            prod = (code[2:0] == 3'd0) ? 32'sd0 :
                   code[3] ? -$signed({11'b0, mag}) : $signed({11'b0, mag});
        end
    endfunction

    wire signed [31:0] p0 = prod(s_data, fcw[c[4:0]]);
    wire signed [31:0] p1 = prod(s_data, fcw[29 + c[4:0]]);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            active <= 1'b0; finished <= 1'b0;
            c <= 6'd0; a0 <= 32'sd0; a1 <= 32'sd0;
            p0_r <= 32'sd0; p1_r <= 32'sd0;
        end else if (start) begin
            active <= 1'b1; finished <= 1'b0;
            c <= 6'd0; a0 <= 32'sd0; a1 <= 32'sd0;
        end else if (active) begin
            if (c != 6'd0) begin
                a0 <= a0 + p0_r;
                a1 <= a1 + p1_r;
            end
            if (c < N) begin
                p0_r <= p0;
                p1_r <= p1;
                c <= c + 6'd1;
            end else begin
                active   <= 1'b0;
                finished <= 1'b1;
            end
        end
    end

    assign acc_fc0 = a0;
    assign acc_fc1 = a1;
    assign D = a1 - a0;
    assign people = $signed(D) > T;
    assign done = finished;
    assign running = active;
endmodule
