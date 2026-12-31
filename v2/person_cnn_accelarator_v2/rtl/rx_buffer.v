`timescale 1ns/1ps
// Stream receiver with pipelined read-modify-write into the packed image.
// Two 4-bit pixels share one 9-bit word; the word read is registered, so the
// merge of a new pixel is performed one cycle later.  A one-word write cache
// handles back-to-back pixels of the same word without stalling the stream.
//
// Reception is controlled by one explicit FSM.  States:
//   IDLE    - no frame in progress, waiting for input_first
//   RX      - frame in progress, no cached word
//   RD      - cached word, read of that word still in flight
//   CACHE   - cached word, read data merged, dirty
//   RD_L    - RD, but input_last was seen (frame ends after the flush)
//   CACHE_L - CACHE, but input_last was seen
//   READY   - frame fully written, frame_ready asserted
module rx_buffer (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        accept,
    input  wire        input_first,
    input  wire        input_last,
    input  wire        pixel_valid,
    input  wire [3:0]  pixel,
    input  wire [5:0]  pos_x,
    input  wire [5:0]  pos_y,
    output wire        frame_ready,
    input  wire [8:0]  rd_word,
    output reg  [9:0]  rd_addr,
    output reg         rd_bank,
    output reg         we0,
    output reg         we1,
    output reg  [9:0]  wr_addr,
    output reg  [8:0]  wr_data
);
    localparam [2:0] S_IDLE    = 3'd0, S_RX      = 3'd1, S_RD     = 3'd2,
                     S_CACHE   = 3'd3, S_RD_L    = 3'd4, S_CACHE_L = 3'd5,
                     S_READY   = 3'd6;

    reg [2:0]  state;
    reg        ready;
    reg [10:0] cw_addr;
    reg [8:0]  cw_data;
    reg [3:0]  pend_pix;
    reg        pend_nib;

    wire cache_valid  = (state == S_RD) || (state == S_CACHE) ||
                        (state == S_RD_L) || (state == S_CACHE_L);
    wire read_pending = (state == S_RD) || (state == S_RD_L);
    wire active       = (state == S_RX) || (state == S_RD) || (state == S_CACHE);

    wire take = accept & pixel_valid & (input_first | active);
    wire [11:0] pix_addr = {pos_y, pos_x};
    wire [10:0] win = pix_addr[11:1];
    wire        nibin = pix_addr[0];
    wire        same_word = (win == cw_addr);

    function [8:0] mrg;
        input [8:0] w;
        input       nb;
        input [3:0] p;
        begin
            mrg = nb ? {1'b0, p, w[3:0]} : {w[8:4], p};
        end
    endfunction

    wire [8:0] d_pend = mrg(rd_word, pend_nib, pend_pix);
    wire [8:0] d_pend_q = take ? mrg(d_pend, nibin, pixel) : d_pend;
    wire [8:0] cw_merge = take ? mrg(cw_data, nibin, pixel) : cw_data;

    // ------------------------------------------------------------------ memory
    always @* begin
        we0 = 1'b0; we1 = 1'b0; wr_addr = 10'd0; wr_data = 9'd0;
        rd_addr = 10'd0; rd_bank = 1'b0;
        if (take) begin
            // Same-word hit keeps the cache in place; no memory access needed.
            if (!(cache_valid && !input_first && same_word)) begin
                if (cache_valid && !input_first) begin
                    we0 = ~cw_addr[10];
                    we1 =  cw_addr[10];
                    wr_addr = cw_addr[9:0];
                    wr_data = read_pending ? d_pend : cw_data;
                end
                rd_addr = win[9:0];
                rd_bank = win[10];
            end
        end else if (cache_valid && !read_pending) begin
            // No pixel this cycle: write back the dirty cached word.
            we0 = ~cw_addr[10];
            we1 =  cw_addr[10];
            wr_addr = cw_addr[9:0];
            wr_data = cw_data;
        end
    end

    // --------------------------------------------------------------------- FSM
    always @(posedge clk) begin
        if (!rst_n) begin
            state    <= S_IDLE;
            ready    <= 1'b0;
            cw_addr  <= 11'd0;
            cw_data  <= 9'd0;
            pend_pix <= 4'd0;
            pend_nib <= 1'b0;
        end else if (accept & input_first & ~pixel_valid) begin
            // Frame restart without a pixel: drop cache and pending read.
            state <= S_RX;
            ready <= 1'b0;
        end else if (take) begin
            ready <= 1'b0;
            if (input_first || !cache_valid) begin
                cw_addr  <= win;
                pend_pix <= pixel;
                pend_nib <= nibin;
                state    <= input_last ? S_RD_L : S_RD;
            end else if (same_word) begin
                cw_data <= read_pending ? d_pend_q : cw_merge;
                state   <= input_last ? S_CACHE_L : S_CACHE;
            end else begin
                cw_addr  <= win;
                pend_pix <= pixel;
                pend_nib <= nibin;
                state    <= input_last ? S_RD_L : S_RD;
            end
        end else begin
            case (state)
                S_RD:      begin cw_data <= d_pend; state <= S_CACHE;   end
                S_RD_L:    begin cw_data <= d_pend; state <= S_CACHE_L; end
                S_CACHE:   state <= S_RX;
                S_CACHE_L: state <= S_READY;
                S_READY:   ready <= 1'b1;
                default:   ; // S_IDLE / S_RX hold
            endcase
        end
    end

    assign frame_ready = ready;
endmodule
