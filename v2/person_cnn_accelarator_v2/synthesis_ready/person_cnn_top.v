`timescale 1ns/1ps
// PersonCnn fused FSMD top level (17 M9K target).
//   3 x 1024x9 banks: phase1 image (2) + L0 ring (1); phase2 L2 ring (2) + L3 ring (1)
//   1 x 4096x6 T1 (L1 pooled output)
//   1 x 2529x32 weight ROM
// All RAM/ROM reads are registered so Quartus infers M9K blocks.
module person_cnn_top (
    input  wire        clk,
    input  wire        rst_n,

    // Single shared SPI slave port: image packets in, result packet out.
    input  wire        spi_sck,
    input  wire        spi_mosi,
    input  wire        spi_cs,
    output wire        spi_miso,
    output reg         spi_busy,
    output wire        spi_result_ready,

    output wire        busy,
    output reg         people,

    // debug / test access
    input  wire [4:0]  dbg_s_c,
    output wire [15:0] dbg_s_data,
    output wire signed [31:0] dbg_D,
    output wire signed [31:0] dbg_acc_fc0,
    output wire signed [31:0] dbg_acc_fc1,
    output wire        dbg_acc_v,
    output wire [2:0]  dbg_acc_layer,
    output wire [5:0]  dbg_acc_y,
    output wire [5:0]  dbg_acc_x,
    output wire [5:0]  dbg_acc_cbase,
    output wire [7:0]  dbg_acc_mask,
    output wire [23:0] dbg_acc_d0, dbg_acc_d1, dbg_acc_d2, dbg_acc_d3,
    output wire [23:0] dbg_acc_d4, dbg_acc_d5, dbg_acc_d6, dbg_acc_d7,
    output wire        dbg_q_v,
    output wire [2:0]  dbg_q_layer,
    output wire [4:0]  dbg_q_c,
    output wire [5:0]  dbg_q_y,
    output wire [5:0]  dbg_q_x,
    output wire [5:0]  dbg_q_data
);
    localparam [2:0] T_IDLE = 3'd0, T_RX = 3'd1, T_RUN = 3'd2,
                     T_DEC  = 3'd3, T_RES = 3'd4, T_GAP = 3'd5;

    reg [2:0] tstate;
    reg [6:0] gap_cnt;

    wire img_phase  = (tstate == T_IDLE) || (tstate == T_RX);
    wire rx_cs      = img_phase ? spi_cs : 1'b1;
    wire tx_cs      = (tstate == T_RES) ? spi_cs : 1'b1;
    wire spi_accept = img_phase;

    // ---------------------------------------------------------------- SPI status
    always @(posedge clk) begin
        if (!rst_n) spi_busy <= 1'b0;
        else        spi_busy <= busy;
    end

    // ---------------------------------------------------------------- scheduling
    wire        job_valid, fc_start, all_done;
    wire [2:0]  job_layer;
    wire [5:0]  job_row;
    wire [5:0]  cfg_cin, cfg_cout;
    wire [6:0]  cfg_hw;
    wire [2:0]  cfg_groups;
    wire        cfg_pool;

    layer_cfg u_lcfg (.layer(job_layer), .cin(cfg_cin), .cout(cfg_cout),
                      .hw(cfg_hw), .groups(cfg_groups), .pool(cfg_pool));

    // ---------------------------------------------------------------- RX image
    wire        rx_we0, rx_we1, rx_rbank;
    wire [9:0]  rx_waddr, rx_raddr;
    wire [8:0]  rx_wdata, rx_rdword;
    wire        frame_ready;

    wire        spi_hdr_ok, spi_input_first, spi_input_last, spi_pixel_valid;
    wire [3:0]  spi_pixel;
    wire [5:0]  spi_pos_x, spi_pos_y;
    wire        spi_err_pulse;
    wire [1:0]  spi_err_code;
    wire [7:0]  spi_err_count;

    wire        spi_frame_start = spi_hdr_ok && spi_accept;
    wire        rx_restart     = spi_hdr_ok;
    wire        rx_input_first = spi_input_first | rx_restart;
    wire        rx_input_last  = spi_input_last;

    rx_buffer u_rx (
        .clk(clk), .rst_n(rst_n), .accept(spi_accept),
        .input_first(rx_input_first), .input_last(rx_input_last),
        .pixel_valid(spi_pixel_valid), .pixel(spi_pixel),
        .pos_x(spi_pos_x), .pos_y(spi_pos_y),
        .frame_ready(frame_ready),
        .rd_word(rx_rdword), .rd_addr(rx_raddr), .rd_bank(rx_rbank),
        .we0(rx_we0), .we1(rx_we1), .wr_addr(rx_waddr), .wr_data(rx_wdata)
    );

    spi_collector_oversample #(.RS_LV(0)) u_spi_rx (
        .clk(clk), .rst_n(rst_n),
        .sck(spi_sck), .mosi(spi_mosi), .cs(rx_cs),
        .accept(spi_accept),
        .hdr_ok(spi_hdr_ok),
        .input_first(spi_input_first), .input_last(spi_input_last),
        .pixel_valid(spi_pixel_valid), .pixel(spi_pixel),
        .pos_x(spi_pos_x), .pos_y(spi_pos_y),
        .err_pulse(spi_err_pulse), .err_code(spi_err_code),
        .err_count(spi_err_count)
    );

    // Sticky per-frame error: any collector error while a frame is being
    // received invalidates the readback result until the next frame start.
    reg frame_err_ff;
    always @(posedge clk) begin
        if (!rst_n)                       frame_err_ff <= 1'b0;
        else if (spi_frame_start)         frame_err_ff <= 1'b0;
        else if (spi_err_pulse &&
                 img_phase)
                                          frame_err_ff <= 1'b1;
    end

    // One-cycle result_valid, asserted one cycle after T_DEC so `people` and
    // `fc_D` are the freshly registered values.
    reg result_valid_ff;
    always @(posedge clk) begin
        if (!rst_n) result_valid_ff <= 1'b0;
        else        result_valid_ff <= (tstate == T_DEC);
    end
    // ---------------------------------------------------------------- conv engine
    wire [11:0] src_addr;
    wire [1:0]  src_bank;
    wire        src_nib;
    wire [8:0]  src_word;
    wire [1:0]  src_bank_d;
    wire        dst_we;
    wire [11:0] dst_addr;
    wire [1:0]  dst_bank;
    wire [5:0]  dst_data;
    wire [5:0]  dst_rd_data;
    wire        dst_rd_en;
    wire [11:0] dst_rd_addr;
    wire [1:0]  dst_rd_bank;
    wire        conv_done;

    wire [4:0]  fc_s_c, conv_s_c;
    wire [15:0] conv_s_data;
    wire        fc_running, fc_done;
    wire signed [31:0] fc_D, fc_a0, fc_a1;
    wire        fc_people;

    // SPI result readback on the shared chip select: result = fc_D,
    // person = registered people.
    wire spi_read_done;
    spi_result_sender #(.RS_LV(0)) u_spi_tx (
        .clk(clk), .rst_n(rst_n),
        .sck(spi_sck), .cs(tx_cs),
        .frame_start(spi_frame_start),
        .result_valid(result_valid_ff),
        .result(fc_D), .person(people),
        .frame_err(frame_err_ff),
        .miso(spi_miso), .result_ready(spi_result_ready),
        .read_done(spi_read_done)
    );

    assign conv_s_c = fc_running ? fc_s_c : dbg_s_c;

    conv_layer u_conv (
        .clk(clk), .rst_n(rst_n), .start(job_valid),
        .layer(job_layer), .row(job_row),
        .cfg_cin(cfg_cin), .cfg_cout(cfg_cout), .cfg_hw(cfg_hw),
        .cfg_groups(cfg_groups), .cfg_pool(cfg_pool),
        .src_addr(src_addr), .src_bank(src_bank), .src_nib(src_nib),
        .src_word(src_word), .src_bank_d(src_bank_d),
        .dst_we(dst_we), .dst_addr(dst_addr), .dst_bank(dst_bank),
        .dst_data(dst_data), .dst_rd_data(dst_rd_data),
        .dst_rd_en(dst_rd_en), .dst_rd_addr(dst_rd_addr), .dst_rd_bank(dst_rd_bank),
        .busy(), .done(conv_done),
        .s_rd_c(conv_s_c), .s_rd_data(conv_s_data),
        .dbg_acc_v(dbg_acc_v), .dbg_acc_layer(dbg_acc_layer),
        .dbg_acc_y(dbg_acc_y), .dbg_acc_x(dbg_acc_x),
        .dbg_acc_cbase(dbg_acc_cbase), .dbg_acc_mask(dbg_acc_mask),
        .dbg_acc_d0(dbg_acc_d0), .dbg_acc_d1(dbg_acc_d1),
        .dbg_acc_d2(dbg_acc_d2), .dbg_acc_d3(dbg_acc_d3),
        .dbg_acc_d4(dbg_acc_d4), .dbg_acc_d5(dbg_acc_d5),
        .dbg_acc_d6(dbg_acc_d6), .dbg_acc_d7(dbg_acc_d7),
        .dbg_q_v(dbg_q_v), .dbg_q_layer(dbg_q_layer),
        .dbg_q_c(dbg_q_c), .dbg_q_y(dbg_q_y), .dbg_q_x(dbg_q_x),
        .dbg_q_data(dbg_q_data)
    );
    assign dbg_s_data = conv_s_data;

    // ---------------------------------------------------------------- memories
    wire [8:0] b0_q, b1_q, b2_q;
    wire [5:0] t1_q;

    wire rx_phase = (tstate == T_IDLE) || (tstate == T_RX);
    reg  rx_bank_d;
    always @(posedge clk) begin
        if (!rst_n) rx_bank_d <= 1'b0;
        else if (rx_phase) rx_bank_d <= rx_rbank;
    end
    wire [9:0] bank_rd = rx_phase ? rx_raddr
                                  : (dst_rd_en ? dst_rd_addr[9:0] : src_addr[9:0]);
    wire [11:0] t1_rd = dst_rd_en ? dst_rd_addr : src_addr;

    wire b0_we = rx_we0 | (dst_we & (dst_bank == 2'd0));
    wire [9:0] b0_addr = rx_we0 ? rx_waddr : dst_addr[9:0];
    wire [8:0] b0_din = rx_we0 ? rx_wdata : {3'b000, dst_data};
    wire b1_we = rx_we1 | (dst_we & (dst_bank == 2'd1));
    wire [9:0] b1_addr = rx_we1 ? rx_waddr : dst_addr[9:0];
    wire [8:0] b1_din = rx_we1 ? rx_wdata : {3'b000, dst_data};
    wire b2_we = dst_we & (dst_bank == 2'd2);

    mem_bank6 u_b0 (.clk(clk), .we(b0_we), .addr(b0_addr), .din(b0_din),
                    .rd_addr(bank_rd), .dout(b0_q));
    mem_bank6 u_b1 (.clk(clk), .we(b1_we), .addr(b1_addr), .din(b1_din),
                    .rd_addr(bank_rd), .dout(b1_q));
    mem_bank6 u_b2 (.clk(clk), .we(b2_we), .addr(dst_addr[9:0]), .din({3'b000, dst_data}),
                    .rd_addr(bank_rd), .dout(b2_q));

    mem_t1 u_t1 (.clk(clk), .we(dst_we & (dst_bank == 2'd3)),
                 .addr(dst_addr), .din(dst_data),
                 .rd_addr(t1_rd), .dout(t1_q));

    assign rx_rdword = rx_bank_d ? b1_q : b0_q;

    assign src_word = (src_bank_d == 2'd0) ? b0_q :
                      (src_bank_d == 2'd1) ? b1_q :
                      (src_bank_d == 2'd2) ? b2_q : {3'b000, t1_q};

    assign dst_rd_data = (dst_rd_bank == 2'd3) ? t1_q :
                         (dst_rd_bank == 2'd2) ? b2_q[5:0] :
                         (dst_rd_bank == 2'd1) ? b1_q[5:0] : b0_q[5:0];

    // ---------------------------------------------------------------- scheduler
    job_sched u_sched (
        .clk(clk), .rst_n(rst_n), .run(tstate == T_RUN),
        .job_done(conv_done), .fc_done(fc_done),
        .job_valid(job_valid), .job_layer(job_layer), .job_row(job_row),
        .fc_start(fc_start), .all_done(all_done)
    );

    // ---------------------------------------------------------------- FC
    gap_fc u_fc (
        .clk(clk), .rst_n(rst_n), .start(fc_start), .s_c(fc_s_c),
        .s_data(conv_s_data), .acc_fc0(fc_a0), .acc_fc1(fc_a1),
        .D(fc_D), .people(fc_people), .done(fc_done), .running(fc_running)
    );
    assign dbg_D = fc_D;
    assign dbg_acc_fc0 = fc_a0;
    assign dbg_acc_fc1 = fc_a1;

    // ---------------------------------------------------------------- top FSM
    // T_IDLE  wait for start header
    // T_RX    image packets; a repeated header restarts the frame
    // T_RUN   convolution/FC compute
    // T_DEC   latch result
    // T_RES   one 48-bit readback on the shared chip select
    // T_GAP   100 clk after the readback completes; all input refused
    always @(posedge clk) begin
        if (!rst_n) begin
            tstate  <= T_IDLE;
            people  <= 1'b0;
            gap_cnt <= 7'd0;
        end else begin
            case (tstate)
                T_IDLE: if (spi_hdr_ok) tstate <= T_RX;
                T_RX:   if (spi_hdr_ok) tstate <= T_RX;
                        else if (frame_ready) tstate <= T_RUN;
                T_RUN:  if (all_done) tstate <= T_DEC;
                T_DEC: begin
                    people <= fc_people;
                    tstate <= T_RES;
                end
                T_RES: if (spi_read_done) begin
                    gap_cnt <= 7'd0;
                    tstate  <= T_GAP;
                end
                T_GAP: begin
                    if (gap_cnt == 7'd99) tstate <= T_IDLE;
                    else                  gap_cnt <= gap_cnt + 7'd1;
                end
                default: tstate <= T_IDLE;
            endcase
        end
    end

    // Busy tracks computation only: its falling edge is the result-ready
    // interrupt for the SPI master.
    assign busy = (tstate == T_RUN) || (tstate == T_DEC);
endmodule
