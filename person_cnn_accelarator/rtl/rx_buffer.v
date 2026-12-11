`timescale 1ns/1ps
// Stream receiver with pipelined read-modify-write into the packed image.
// Two 4-bit pixels share one 9-bit word; the word read is registered, so the
// merge of a new pixel is performed one cycle later.  A one-word write cache
// handles back-to-back pixels of the same word without stalling the stream.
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
    reg active, ready, last_pending;
    reg cw_valid, wait_d;
    reg [10:0] cw_addr;
    reg [8:0]  cw_data;
    reg [3:0]  pend_pix;
    reg        pend_nib;

    wire take = accept & pixel_valid & (input_first | active);
    wire [11:0] pix_addr = {pos_y, pos_x};
    wire [10:0] win = pix_addr[11:1];
    wire        nibin = pix_addr[0];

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
    wire cw_v = cw_valid & ~input_first;
    wire wd_v = wait_d & ~input_first;

    always @* begin
        we0 = 1'b0; we1 = 1'b0; wr_addr = 10'd0; wr_data = 9'd0;
        rd_addr = 10'd0; rd_bank = 1'b0;
        if (take) begin
            if (cw_v && (cw_addr == win)) begin
                // same word: merge; no memory access needed
            end else begin
                if (cw_v) begin
                    we0 = ~cw_addr[10];
                    we1 =  cw_addr[10];
                    wr_addr = cw_addr[9:0];
                    wr_data = wd_v ? d_pend : cw_data;
                end
                rd_addr = win[9:0];
                rd_bank = win[10];
            end
        end else begin
            if (!wait_d && cw_valid) begin
                we0 = ~cw_addr[10];
                we1 =  cw_addr[10];
                wr_addr = cw_addr[9:0];
                wr_data = cw_data;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            active <= 1'b0; ready <= 1'b0; last_pending <= 1'b0;
            cw_valid <= 1'b0; wait_d <= 1'b0; cw_addr <= 11'd0; cw_data <= 9'd0;
            pend_pix <= 4'd0; pend_nib <= 1'b0;
        end else begin
            if (accept & input_first) begin
                active <= 1'b1; ready <= 1'b0; last_pending <= 1'b0;
                cw_valid <= 1'b0; wait_d <= 1'b0;
            end
            if (take) begin
                if (cw_v && (cw_addr == win)) begin
                    if (wd_v) begin
                        cw_data <= d_pend_q;
                        wait_d  <= 1'b0;
                    end else begin
                        cw_data <= cw_merge;
                    end
                end else begin
                    cw_valid <= 1'b1;
                    cw_addr  <= win;
                    pend_pix <= pixel;
                    pend_nib <= nibin;
                    wait_d   <= 1'b1;
                end
                if (input_last) begin
                    active <= 1'b0;
                    last_pending <= 1'b1;
                end
            end else if (!(accept & input_first)) begin
                if (wait_d) begin
                    cw_data <= d_pend;
                    wait_d  <= 1'b0;
                end else if (cw_valid) begin
                    cw_valid <= 1'b0;
                end else if (last_pending) begin
                    ready <= 1'b1;
                    last_pending <= 1'b0;
                end
            end
        end
    end

    assign frame_ready = ready;
endmodule
