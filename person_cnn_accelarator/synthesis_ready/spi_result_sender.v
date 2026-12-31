`default_nettype none

// SPI-slave readback front end for person_cnn_top: latches a 32-bit result,
// person flag and frame-error flag, builds {result, person, frame_err, crc8},
// and shifts 48 bits out on miso while the master holds the shared chip select
// low. One complete 48-bit transaction consumes the packet: read_done pulses,
// result_ready falls, and further reads drive zero.
module spi_result_sender #(
    parameter RS_LV = 0              //! reset active level (0 = active-low)
) (
    input  wire        clk,          //! FPGA system clock, 50 MHz
    input  wire        rst_n,        //! synchronous reset, asserted when == RS_LV
    input  wire        sck,          //! SPI clock, asynchronous, <= clk/8 (6.25 MHz at 50 MHz)
    input  wire        cs,           //! active-low shared chip select, asynchronous
    input  wire        frame_start,  //! one-cycle pulse at the start of a new image frame
    input  wire        result_valid, //! one-cycle pulse: new CNN result available
    input  wire [31:0] result,       //! CNN result word
    input  wire        person,       //! person-detection flag
    input  wire        frame_err,    //! sticky per-frame error flag from the collector
    output reg         miso,         //! SPI data, mode 0, MSB first
    output reg         result_ready, //! packet available / master may read, level
    output reg         read_done     //! one-cycle pulse: 48-bit readback completed
);

    //==========================================================================
    // Local Parameters
    //==========================================================================

    localparam [1:0] S_IDLE  = 2'd0;
    localparam [1:0] S_SHIFT = 2'd1;
    localparam [1:0] S_DONE  = 2'd2;

    localparam [5:0]  BIT_LAST = 6'd47;
    localparam [7:0]  CRC_POLY = 8'h07;   // x^8 + x^2 + x + 1
    localparam [7:0]  CRC_INIT = 8'hFF;   // nonzero: an all-zero packet is invalid

    //==========================================================================
    // Asynchronous Input Synchronizers
    //==========================================================================

    reg sck_meta_ff, sck_sync_ff, sck_prev_ff;
    reg cs_meta_ff, cs_sync_ff;

    always @(posedge clk) begin
        if (rst_n == RS_LV) begin
            sck_meta_ff <= 1'b0;   // CDC: sck
            sck_sync_ff <= 1'b0;
            sck_prev_ff <= 1'b0;
            cs_meta_ff  <= 1'b1;   // CDC: cs_tx, idle high
            cs_sync_ff  <= 1'b1;
        end else begin
            sck_meta_ff <= sck;
            sck_sync_ff <= sck_meta_ff;
            sck_prev_ff <= sck_sync_ff;
            cs_meta_ff  <= cs;   // CDC: cs, idle high
            cs_sync_ff  <= cs_meta_ff;
        end
    end

    wire sck_rise = sck_sync_ff & ~sck_prev_ff;

    //==========================================================================
    // Packet FSM
    //==========================================================================

    reg [1:0] state_ff, state_ns;
    reg [5:0] bit_cnt_ff;
    reg       tx_loaded_ff;

    always @* begin
        state_ns = S_IDLE;
        case (state_ff)
            S_IDLE: if (!cs_sync_ff && tx_loaded_ff) state_ns = S_SHIFT;
                    else state_ns = S_IDLE;
            S_SHIFT: if (cs_sync_ff) state_ns = S_IDLE;
                     else if (sck_rise && (bit_cnt_ff == BIT_LAST)) state_ns = S_DONE;
                     else state_ns = S_SHIFT;
            S_DONE: if (cs_sync_ff) state_ns = S_IDLE;
                    else state_ns = S_DONE;
            default: state_ns = S_IDLE;
        endcase
    end

    always @(posedge clk) begin
        if (rst_n == RS_LV) state_ff <= S_IDLE;
        else                state_ff <= state_ns;
    end

    wire enter_shift = (state_ff == S_IDLE) && !cs_sync_ff && tx_loaded_ff;
    wire read_complete = (state_ff == S_DONE) && cs_sync_ff;

    //==========================================================================
    // Result Latch and TX Load
    //==========================================================================

    reg [33:0] res_ff;       // {frame_err, person, result}
    reg        res_pend_ff;
    reg [47:0] tx_ff;        // stored packet; consumed by one complete readback
    reg [47:0] tx_sr_ff;     // per-transaction shift copy

    wire [33:0] res_next = {frame_err, person, result};

    function [7:0] crc8;
        input [39:0] v;
        reg   [7:0]  c;
        reg          msb;
        integer      i;
        begin
            c = CRC_INIT;
            for (i = 39; i >= 0; i = i - 1) begin
                msb = c[7];
                c   = {c[6:0], 1'b0};
                if (msb ^ v[i])
                    c = c ^ CRC_POLY;
            end
            crc8 = c;
        end
    endfunction

    wire [39:0] crc_payload = {res_ff[31:0], res_ff[32], res_ff[33], 6'b0};
    wire [7:0]  crc_next    = crc8(crc_payload);
    wire [47:0] tx_next     = {res_ff[31:0], res_ff[32], res_ff[33], 6'b0, crc_next};

    wire load_now = (state_ff == S_IDLE) && cs_sync_ff && res_pend_ff;

    always @(posedge clk) begin
        read_done <= 1'b0;
        if (rst_n == RS_LV) begin
            res_ff      <= 34'd0;
            res_pend_ff <= 1'b0;
            tx_loaded_ff<= 1'b0;
            result_ready<= 1'b0;
        end else if (read_complete) begin
            tx_loaded_ff <= 1'b0;
            result_ready <= 1'b0;
            res_pend_ff  <= 1'b0;
            read_done    <= 1'b1;
        end else if (frame_start) begin
            res_pend_ff <= 1'b0;
            tx_loaded_ff<= 1'b0;
            result_ready<= 1'b0;
        end else begin
            if (result_valid)
                res_ff <= res_next;

            if (load_now) begin
                tx_loaded_ff <= 1'b1;
                result_ready <= 1'b1;
                res_pend_ff  <= result_valid;
            end else if (result_valid) begin
                res_pend_ff <= 1'b1;
            end
        end
    end

    //==========================================================================
    // Readback Shift and Bit Counter
    //==========================================================================

    always @(posedge clk) begin
        if (rst_n == RS_LV) begin
            bit_cnt_ff <= 6'd0;
            tx_ff      <= 48'd0;
            tx_sr_ff   <= 48'd0;
            miso       <= 1'b0;
        end else if (load_now) begin
            tx_ff      <= tx_next;
        end else if (enter_shift) begin
            bit_cnt_ff <= 6'd0;
            tx_sr_ff   <= tx_ff;
            miso       <= tx_ff[47];
        end else if ((state_ff == S_SHIFT) && sck_rise) begin
            if (bit_cnt_ff == BIT_LAST) begin
                miso       <= 1'b0;
            end else begin
                tx_sr_ff   <= {tx_sr_ff[46:0], 1'b0};
                miso       <= tx_sr_ff[46];
                bit_cnt_ff <= bit_cnt_ff + 6'd1;
            end
        end else if (((state_ff == S_SHIFT) && cs_sync_ff) ||
                     (state_ff == S_IDLE) || (state_ff == S_DONE)) begin
            miso <= 1'b0;
        end
    end

endmodule

`default_nettype wire
