`timescale 1ns/1ps
// Fused row scheduler (GOALS.md 4.4):
//   Phase 1: for q=0..15, produce L0 pooled rows up to min(2q+2,31), then L1
//            conv rows 2q and 2q+1 (L1 pooling writes T1).
//   Phase 2: for pq=0..7, produce L2 rows up to min(2pq+2,15), then L3 conv
//            rows 2pq and 2pq+1 (L3 pooling writes the L4 ring).  After a
//            completed L3 pooled row, compute the L4 row that becomes ready.
// One job = one convolution output row.
module job_sched (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire        job_done,
    input  wire        fc_done,

    output wire        job_valid,
    output reg  [2:0]  job_layer,
    output reg  [5:0]  job_row,
    output wire        fc_start,
    output reg         all_done
);
    localparam [3:0] S_IDLE   = 4'd0,
                     S_P1CK   = 4'd1,
                     S_ISSUE  = 4'd2,
                     S_WAIT   = 4'd3,
                     S_AFTER  = 4'd4,
                     S_P2CK   = 4'd5,
                     S_FCST   = 4'd6,
                     S_FCW    = 4'd7,
                     S_DONE   = 4'd8;

    localparam [3:0] K_L0A=4'd0, K_L0B=4'd1, K_L1A=4'd2, K_L1B=4'd3,
                     K_L2=4'd4, K_L3A=4'd5, K_L3B=4'd6,
                     K_L4M=4'd7, K_L4L=4'd8;

    reg [3:0] state;
    reg [3:0] kind;
    reg [4:0] q;        // phase-1 L1 pooled row
    reg [5:0] next_l0;  // next L0 pooled row to produce
    reg [3:0] pq;       // phase-2 L3 pooled row
    reg [4:0] next_l2;  // next L2 row to produce
    reg       last_l4;

    wire [5:0] tgt0 = ({1'b0, q} * 6'd2 + 6'd2 > 6'd31) ? 6'd31 : ({1'b0, q} * 6'd2 + 6'd2);
    wire [4:0] pq2  = {pq, 1'b0};
    wire [4:0] tgt2 = (pq2 + 5'd2 > 5'd15) ? 5'd15 : (pq2 + 5'd2);

    assign job_valid = (state == S_ISSUE);
    assign fc_start  = (state == S_FCST);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= S_IDLE;
            kind <= 4'd0; q <= 5'd0; next_l0 <= 6'd0; pq <= 4'd0;
            next_l2 <= 5'd0; last_l4 <= 1'b0; all_done <= 1'b0;
            job_layer <= 3'd0; job_row <= 6'd0;
        end else if (!run) begin
            state <= S_IDLE;
            all_done <= 1'b0;
        end else begin
            case (state)
                S_IDLE: begin
                    q <= 5'd0; next_l0 <= 6'd0; pq <= 4'd0; next_l2 <= 5'd0;
                    last_l4 <= 1'b0; all_done <= 1'b0;
                    state <= S_P1CK;
                end
                S_P1CK: begin
                    if (q == 5'd16) begin
                        pq <= 4'd0; next_l2 <= 5'd0;
                        state <= S_P2CK;
                    end else if (next_l0 <= tgt0) begin
                        job_layer <= 3'd0;
                        job_row   <= {next_l0[4:0], 1'b0};
                        kind <= K_L0A;
                        state <= S_ISSUE;
                    end else begin
                        job_layer <= 3'd1;
                        job_row   <= {q, 1'b0};
                        kind <= K_L1A;
                        state <= S_ISSUE;
                    end
                end
                S_ISSUE: state <= S_WAIT;
                S_WAIT: if (job_done) state <= S_AFTER;
                S_AFTER: begin
                    case (kind)
                        K_L0A: begin
                            next_l0 <= next_l0 + 6'd1;
                            job_layer <= 3'd0;
                            job_row   <= job_row + 6'd1;
                            kind <= K_L0B;
                            state <= S_ISSUE;
                        end
                        K_L0B: state <= S_P1CK;
                        K_L1A: begin
                            job_layer <= 3'd1;
                            job_row   <= job_row + 6'd1;
                            kind <= K_L1B;
                            state <= S_ISSUE;
                        end
                        K_L1B: begin
                            q <= q + 5'd1;
                            state <= S_P1CK;
                        end
                        K_L2: begin
                            next_l2 <= next_l2 + 5'd1;
                            state <= S_P2CK;
                        end
                        K_L3A: begin
                            job_layer <= 3'd3;
                            job_row   <= job_row + 6'd1;
                            kind <= K_L3B;
                            state <= S_ISSUE;
                        end
                        K_L3B: begin
                            if (pq != 4'd0) begin
                                job_layer <= 3'd4;
                                job_row   <= {1'b0, pq - 4'd1};
                                kind <= K_L4M;
                                state <= S_ISSUE;
                            end else begin
                                pq <= pq + 4'd1;
                                state <= S_P2CK;
                            end
                        end
                        K_L4M: begin
                            pq <= pq + 4'd1;
                            state <= S_P2CK;
                        end
                        K_L4L: state <= S_FCST;
                        default: state <= S_P2CK;
                    endcase
                end
                S_P2CK: begin
                    if (pq == 4'd8) begin
                        if (!last_l4) begin
                            last_l4 <= 1'b1;
                            job_layer <= 3'd4;
                            job_row   <= 6'd7;
                            kind <= K_L4L;
                            state <= S_ISSUE;
                        end else begin
                            state <= S_FCST;
                        end
                    end else if (next_l2 <= tgt2) begin
                        job_layer <= 3'd2;
                        job_row   <= {1'b0, next_l2};
                        kind <= K_L2;
                        state <= S_ISSUE;
                    end else begin
                        job_layer <= 3'd3;
                        job_row   <= {pq, 1'b0};
                        kind <= K_L3A;
                        state <= S_ISSUE;
                    end
                end
                S_FCST: state <= S_FCW;
                S_FCW: if (fc_done) begin all_done <= 1'b1; state <= S_DONE; end
                S_DONE: all_done <= 1'b1;
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
