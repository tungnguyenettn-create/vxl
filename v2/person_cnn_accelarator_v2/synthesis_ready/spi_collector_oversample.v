`default_nettype none

// SPI-slave front end for rx_buffer: oversamples SCK with the 50 MHz system
// clock, decodes an 8-bit header (`HDR_VAL`) followed by one 4-byte packet per
// pixel, emits accept-qualified registered pixel beats, derives frame flags
// from the packet position, and reports error state. A repeated header while a
// frame is in progress restarts the frame. The master-facing busy line comes
// from person_cnn_top, not this module.
module spi_collector_oversample #(
    parameter RS_LV = 0              //! reset active level (0 = active-low)
) (
    input  wire       clk,           //! FPGA system clock, 50 MHz
    input  wire       rst_n,         //! synchronous reset, asserted when == RS_LV
    input  wire       sck,           //! SPI clock, nominal 2.5 MHz, max 12.5 MHz, asynchronous
    input  wire       mosi,          //! SPI data, mode 0, MSB first
    input  wire       cs,            //! active-low chip select, frames one packet
    input  wire       accept,        //! top stream-accept level, same net as rx_buffer.accept
    output reg        hdr_ok,        //! one-cycle pulse for an accepted start header
    output reg        input_first,   //! frame-start pulse, only with the valid (0,0) pixel
    output reg        input_last,    //! frame-end pulse, only with the valid (63,63) pixel
    output reg        pixel_valid,   //! one-cycle pulse for an accepted valid packet
    output reg  [3:0] pixel,         //! decoded pixel value
    output reg  [5:0] pos_x,         //! decoded pixel column
    output reg  [5:0] pos_y,         //! decoded pixel row
    output reg        err_pulse,     //! one-cycle pulse for a rejected, refused, or protocol error
    output reg  [1:0] err_code,      //! error class with err_pulse: 01 bad packet, 10 refused, 11 protocol
    output reg  [7:0] err_count      //! saturating count of error events
);

    //==========================================================================
    // Local Parameters
    //==========================================================================

    localparam [1:0] S_IDLE = 2'd0;
    localparam [1:0] S_RECV = 2'd1;
    localparam [1:0] S_DONE = 2'd2;

    localparam [1:0] ERR_NONE    = 2'd0;
    localparam [1:0] ERR_PKT     = 2'd1;
    localparam [1:0] ERR_REFUSED = 2'd2;
    localparam [1:0] ERR_PROTO   = 2'd3;

    localparam [3:0]  CRC_POLY  = 4'h3;   // x^4 + x + 1
    localparam [3:0]  CRC_INIT  = 4'hF;
    localparam [3:0]  SYNC_NIB  = 4'b1010;
    localparam [7:0]  HDR_VAL   = 8'hA5;
    localparam [5:0]  BIT_LAST  = 6'd31;
    localparam [11:0] PKT_LAST  = 12'd4095;
    localparam [7:0]  ERR_MAX   = 8'd255;

    //==========================================================================
    // Asynchronous Input Synchronizers
    //==========================================================================

    reg sck_meta_ff, sck_sync_ff, sck_prev_ff;
    reg mosi_meta_ff, mosi_sync_ff;
    reg cs_meta_ff, cs_sync_ff;

    always @(posedge clk) begin
        if (rst_n == RS_LV) begin
            sck_meta_ff  <= 1'b0;   // CDC: sck
            sck_sync_ff  <= 1'b0;
            sck_prev_ff  <= 1'b0;
            mosi_meta_ff <= 1'b0;   // CDC: mosi
            mosi_sync_ff <= 1'b0;
            cs_meta_ff   <= 1'b1;   // CDC: cs, idle high
            cs_sync_ff   <= 1'b1;
        end else begin
            sck_meta_ff  <= sck;
            sck_sync_ff  <= sck_meta_ff;
            sck_prev_ff  <= sck_sync_ff;
            mosi_meta_ff <= mosi;
            mosi_sync_ff <= mosi_meta_ff;
            cs_meta_ff   <= cs;
            cs_sync_ff   <= cs_meta_ff;
        end
    end

    wire sck_rise = sck_sync_ff & ~sck_prev_ff;

    //==========================================================================
    // Packet FSM
    //==========================================================================

    reg [1:0] state_ff, state_ns;

    always @* begin
        state_ns = S_IDLE;
        case (state_ff)
            S_IDLE: if (!cs_sync_ff) state_ns = S_RECV;
            S_RECV: if (cs_sync_ff) state_ns = S_IDLE;
                    else if (sck_rise && (bit_cnt_ff == BIT_LAST)) state_ns = S_DONE;
                    else state_ns = S_RECV;
            S_DONE: if (cs_sync_ff) state_ns = S_IDLE;
                    else state_ns = S_DONE;
            default: state_ns = S_IDLE;
        endcase
    end

    always @(posedge clk) begin
        if (rst_n == RS_LV) state_ff <= S_IDLE;
        else                state_ff <= state_ns;
    end

    //==========================================================================
    // Bit Counter and Shift Register
    //==========================================================================

    reg [5:0]  bit_cnt_ff;
    reg [31:0] sr_ff;

    wire [31:0] sr_next = {sr_ff[30:0], mosi_sync_ff};

    always @(posedge clk) begin
        if (rst_n == RS_LV) begin
            bit_cnt_ff <= 6'd0;
            sr_ff      <= 32'd0;
        end else if (cs_sync_ff) begin
            bit_cnt_ff <= 6'd0;
            sr_ff      <= 32'd0;
        end else if ((state_ff == S_RECV) && sck_rise) begin
            sr_ff <= sr_next;
            if (bit_cnt_ff != BIT_LAST)
                bit_cnt_ff <= bit_cnt_ff + 6'd1;
        end
    end

    //==========================================================================
    // Packet Decode and Validation
    //==========================================================================

    function [3:0] crc4;
        input [23:0] v;
        reg   [3:0]  c;
        reg          msb;
        integer      i;
        begin
            c = CRC_INIT;
            for (i = 23; i >= 0; i = i - 1) begin
                msb = c[3];
                c   = {c[2:0], 1'b0};
                if (msb ^ v[i])
                    c = c ^ CRC_POLY;
            end
            crc4 = c;
        end
    endfunction

    wire        decode_now = (state_ff == S_RECV) && sck_rise && (bit_cnt_ff == BIT_LAST);
    wire [23:0] cur_payload = sr_next[31:8];
    wire [3:0]  cur_crc     = crc4(cur_payload);

    wire pkt_hdr_ok = (sr_next[31:30] == 2'b01) &&
                      (sr_next[25:24] == 2'b10) &&
                      (sr_next[23:22] == 2'b11) &&
                      (sr_next[15:14] == 2'b00);
    wire sync_ok = (sr_next[7:4] == SYNC_NIB);
    wire crc_ok  = (sr_next[3:0] == cur_crc);
    wire pkt_ok  = pkt_hdr_ok && sync_ok && crc_ok;

    wire [3:0] dec_pixel = sr_next[29:26];
    wire [5:0] dec_pos_x = sr_next[21:16];
    wire [5:0] dec_pos_y = sr_next[13:8];

    wire pos_first = (dec_pos_x == 6'd0) && (dec_pos_y == 6'd0);
    wire pos_last  = (dec_pos_x == 6'd63) && (dec_pos_y == 6'd63);

    wire abort_evt = (state_ff == S_RECV) && cs_sync_ff;
    wire extra_evt = (state_ff == S_DONE) && sck_rise;

    // A start header is exactly 8 SCK edges followed by CS rising. Any other
    // short transaction is a protocol error.
    wire [7:0] rx_byte   = sr_ff[7:0];
    wire       hdr_valid = (bit_cnt_ff == 6'd8) && (rx_byte == HDR_VAL);

    reg hdr_seen_ff;

    wire beat_ok     = decode_now && pkt_ok &&  accept &&  hdr_seen_ff;
    wire pkt_bad     = decode_now && !pkt_ok;
    wire pkt_no_hdr  = decode_now && pkt_ok &&  accept && !hdr_seen_ff;
    wire pkt_refused = decode_now && pkt_ok && !accept;

    //==========================================================================
    // Frame Counter and Error Reporting
    //==========================================================================

    reg [11:0] pkt_cnt_ff;

    wire err_inc = (err_count != ERR_MAX);

    always @(posedge clk) begin
        if (rst_n == RS_LV) begin
            hdr_ok       <= 1'b0;
            hdr_seen_ff  <= 1'b0;
            input_first  <= 1'b0;
            input_last   <= 1'b0;
            pixel_valid  <= 1'b0;
            pixel        <= 4'd0;
            pos_x        <= 6'd0;
            pos_y        <= 6'd0;
            err_pulse    <= 1'b0;
            err_code     <= ERR_NONE;
            err_count    <= 8'd0;
            pkt_cnt_ff   <= 12'd0;
        end else begin
            hdr_ok      <= 1'b0;
            input_first <= 1'b0;
            input_last  <= 1'b0;
            pixel_valid <= 1'b0;
            err_pulse   <= 1'b0;
            err_code    <= ERR_NONE;

            if (abort_evt) begin
                if (hdr_valid && accept) begin
                    hdr_ok      <= 1'b1;
                    hdr_seen_ff <= 1'b1;
                    pkt_cnt_ff  <= 12'd0;
                end else begin
                    err_pulse <= 1'b1;
                    err_code  <= hdr_valid ? ERR_REFUSED : ERR_PROTO;
                    if (err_inc) err_count <= err_count + 8'd1;
                end
            end else if (extra_evt) begin
                err_pulse <= 1'b1;
                err_code  <= ERR_PROTO;
                if (err_inc) err_count <= err_count + 8'd1;
            end else if (beat_ok) begin
                pixel_valid <= 1'b1;
                pixel       <= dec_pixel;
                pos_x       <= dec_pos_x;
                pos_y       <= dec_pos_y;
                input_first <= pos_first;
                input_last  <= pos_last;

                if (pos_first) begin
                    if (pkt_cnt_ff != 12'd0) begin
                        err_pulse <= 1'b1;
                        err_code  <= ERR_PROTO;
                        if (err_inc) err_count <= err_count + 8'd1;
                    end
                    pkt_cnt_ff <= 12'd1;
                end else if (pos_last) begin
                    if (pkt_cnt_ff != PKT_LAST) begin
                        err_pulse <= 1'b1;
                        err_code  <= ERR_PROTO;
                        if (err_inc) err_count <= err_count + 8'd1;
                    end
                    pkt_cnt_ff  <= 12'd0;
                    hdr_seen_ff <= 1'b0;
                end else if (pkt_cnt_ff != PKT_LAST) begin
                    pkt_cnt_ff <= pkt_cnt_ff + 12'd1;
                end
            end else if (pkt_no_hdr) begin
                err_pulse <= 1'b1;
                err_code  <= ERR_PROTO;
                if (err_inc) err_count <= err_count + 8'd1;
            end else if (pkt_bad) begin
                err_pulse <= 1'b1;
                err_code  <= ERR_PKT;
                if (err_inc) err_count <= err_count + 8'd1;
            end else if (pkt_refused) begin
                err_pulse <= 1'b1;
                err_code  <= ERR_REFUSED;
                if (err_inc) err_count <= err_count + 8'd1;
            end
        end
    end

endmodule

`default_nettype wire
