`timescale 1ns/1ps
// PersonCnn fused FSMD top level (17 M9K target).
//   3 x 1024x9 banks: phase1 image (2) + L0 ring (1); phase2 L2 ring (2) + L3 ring (1)
//   1 x 4096x6 T1 (L1 pooled output)
//   1 x 2529x32 weight ROM
// All RAM/ROM reads are registered so Quartus infers M9K blocks.
module person_cnn_top (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        input_first,
    input  wire        input_last,
    input  wire        pixel_valid,
    input  wire [3:0]  pixel,
    input  wire [5:0]  pos_x,
    input  wire [5:0]  pos_y,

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
    localparam [1:0] T_IDLE = 2'd0, T_RX = 2'd1, T_RUN = 2'd2, T_DEC = 2'd3;

    reg [1:0] tstate;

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

    rx_buffer u_rx (
        .clk(clk), .rst_n(rst_n), .accept(tstate == T_IDLE || tstate == T_RX),
        .input_first(input_first), .input_last(input_last),
        .pixel_valid(pixel_valid), .pixel(pixel), .pos_x(pos_x), .pos_y(pos_y),
        .frame_ready(frame_ready),
        .rd_word(rx_rdword), .rd_addr(rx_raddr), .rd_bank(rx_rbank),
        .we0(rx_we0), .we1(rx_we1), .wr_addr(rx_waddr), .wr_data(rx_wdata)
    );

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
    always @(posedge clk or negedge rst_n) begin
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
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tstate <= T_IDLE;
            people <= 1'b0;
        end else begin
            case (tstate)
                T_IDLE: if (input_first) tstate <= T_RX;
                T_RX:   if (frame_ready) tstate <= T_RUN;
                T_RUN:  if (all_done) tstate <= T_DEC;
                T_DEC: begin
                    people <= fc_people;
                    tstate <= T_IDLE;
                end
            endcase
        end
    end

    assign busy = (tstate != T_IDLE);
endmodule
