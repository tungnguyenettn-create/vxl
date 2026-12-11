`timescale 1ns/1ps
// Row-based fused convolution engine, pipelined for 80 MHz.
//  - One shared requant multiplier pair, time-multiplexed over the 8 lanes
//    (8 issue cycles) with a 3-stage pipeline:
//       S0 select acc/BN  -> S1 multiply (DSP reg) -> S2 q/clamp
//       -> S3 pool + write decision -> registered RAM write port.
//  - Source/weight reads are registered and issued one cycle ahead.
//  - Pool read-modify-write is prefetched one lane ahead in S2.
module conv_layer (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,

    input  wire [2:0]  layer,
    input  wire [5:0]  row,
    input  wire [5:0]  cfg_cin,
    input  wire [5:0]  cfg_cout,
    input  wire [6:0]  cfg_hw,
    input  wire [2:0]  cfg_groups,
    input  wire        cfg_pool,

    output reg  [11:0] src_addr,
    output reg  [1:0]  src_bank,
    output reg         src_nib,
    input  wire [8:0]  src_word,
    output reg  [1:0]  src_bank_d,

    output wire        dst_rd_en,
    output reg  [11:0] dst_rd_addr,
    output wire [1:0]  dst_rd_bank,
    input  wire [5:0]  dst_rd_data,

    output reg         dst_we,
    output reg  [11:0] dst_addr,
    output reg  [1:0]  dst_bank,
    output reg  [5:0]  dst_data,

    output wire        busy,
    output wire        done,

    input  wire [4:0]  s_rd_c,
    output wire [15:0] s_rd_data,

    // debug taps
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
    localparam [2:0] IDLE = 3'd0, CLR = 3'd1, ACC = 3'd2, DRAIN = 3'd3, DONE = 3'd4;

    reg [2:0] state;
    reg [5:0] x;
    reg [2:0] g;
    reg [5:0] a_ci;
    reg [3:0] a_k;
    reg [9:0] ac_cnt;
    reg [9:0] issue_cnt;
    reg [5:0] pix_p;
    reg [31:0] codes_p;
    reg        valid_p;
    reg        tap_v, tap_v_q, tap_v_p;
    reg [15:0] wgt_base;
    reg [2:0] iss;
    reg [2:0] flush;
    reg       valid_d, nib_d;

    // ---------------------------------------------------------------- tap / source
    wire [2:0] ky = (a_k >= 4'd6) ? 3'd2 : (a_k >= 4'd3) ? 3'd1 : 3'd0;
    wire [3:0] kx = a_k - {1'b0, ky} * 4'd3;

    wire signed [7:0] iy_s = $signed({2'b00, row}) + $signed({5'b0, ky}) - 8'sd1;
    wire signed [7:0] ix_s = $signed({2'b00, x})   + $signed({5'b0, kx}) - 8'sd1;
    wire in_y = (!iy_s[7]) && ({1'b0, iy_s[6:0]} < cfg_hw);
    wire in_x = (!ix_s[7]) && ({1'b0, ix_s[6:0]} < cfg_hw);
    wire in_bounds = in_y && in_x;
    wire [5:0] iy = iy_s[5:0];
    wire [5:0] ix = ix_s[5:0];

    wire [11:0] img_idx  = ({6'b0, iy} << 6) + {6'b0, ix};
    wire [10:0] img_word = img_idx[11:1];

    wire [11:0] l1_addr = (({9'b0, iy[1:0]} * 12'd8 + {6'b0, a_ci}) * 12'd32) + {6'b0, ix};
    wire [11:0] l2_addr = ({6'b0, a_ci} * 12'd256) + ({6'b0, iy} * 12'd16) + {6'b0, ix};
    wire [12:0] l3_log  = ((({10'b0, iy[1:0]} * 13'd23 + {7'b0, a_ci}) * 13'd16) + {7'b0, ix});
    wire [11:0] l4_addr = ((({10'b0, iy[1:0]} * 12'd31 + {6'b0, a_ci}) * 12'd8) + {6'b0, ix});

    always @* begin
        src_addr = 12'd0;
        src_bank = 2'd0;
        src_nib  = 1'b0;
        case (layer)
            3'd0: begin src_addr = {1'b0, img_word};  src_bank = {1'b0, img_word[10]}; src_nib = img_idx[0]; end
            3'd1: begin src_addr = l1_addr;           src_bank = 2'd2; end
            3'd2: begin src_addr = l2_addr;           src_bank = 2'd3; end
            3'd3: begin src_addr = l3_log[11:0];      src_bank = {1'b0, l3_log[10]}; end
            default: begin src_addr = l4_addr;        src_bank = 2'd2; end
        endcase
    end

    wire [5:0] pix = !valid_d ? 6'd0 :
                     (layer == 3'd0) ? (nib_d ? {2'b0, src_word[7:4]} : {2'b0, src_word[3:0]})
                                     : src_word[5:0];

    wire [9:0] ntap = {4'b0, cfg_cin} * 10'd9;

    wire [15:0] layer_base = (layer == 3'd0) ? 16'd0 :
                             (layer == 3'd1) ? 16'd9 :
                             (layer == 3'd2) ? 16'd153 :
                             (layer == 3'd3) ? 16'd585 : 16'd1413;
    wire [15:0] cin9 = {10'd0, cfg_cin} * 16'd9;
    wire [15:0] waddr16 = wgt_base + ({10'd0, a_ci} * 16'd9) + {12'd0, a_k};
    wire [31:0] wword;
    weight_rom u_wrom (.clk(clk), .addr(waddr16[11:0]), .dout(wword));

    wire [191:0] acc_flat;
    pe_array u_pes (
        .clk(clk), .rst_n(rst_n),
        .clear(state == CLR), .en(state == ACC && tap_v_p),
        .codes(codes_p), .x(pix_p), .acc_flat(acc_flat)
    );

    // ---------------------------------------------------------------- requant pipeline
    wire [4:0] sh = (layer == 3'd0) ? 5'd19 :
                    (layer == 3'd1) ? 5'd21 :
                    (layer == 3'd2) ? 5'd22 :
                    (layer == 3'd3) ? 5'd22 : 5'd23;

    wire [5:0] c_iss = {g, 3'b000} + {3'b000, iss};
    wire signed [23:0] acc_iss = acc_flat[24*iss +: 24];

    wire signed [15:0] m_iss;
    wire signed [29:0] bq_iss;
    bn_rom u_bn (.layer(layer), .c(c_iss[4:0]), .m(m_iss), .bq(bq_iss));

    wire signed [28:0] p_lo_c = $signed({1'b0, acc_iss[11:0]}) * m_iss;
    wire signed [27:0] p_hi_c = $signed(acc_iss[23:12]) * m_iss;

    // destination address for the lane being issued
    wire [5:0] slot0 = {4'b0, (row[5:1] & 2'b11)};
    wire [5:0] slotL3 = {4'b0, (row[5:1] & 2'b11)};
    wire [11:0] e0 = (((slot0 * 12'd8 + {6'b0, c_iss}) * 12'd32) + {7'b0, x[5:1]});
    wire [11:0] e1 = ({6'b0, c_iss} * 12'd256) + ({6'b0, row[5:1]} * 12'd16) + {7'b0, x[5:1]};
    wire [12:0] e2 = ((({10'b0, row[1:0]} * 13'd23 + {7'b0, c_iss}) * 13'd16) + {7'b0, x});
    wire [11:0] e3 = (((slotL3 * 12'd31 + {6'b0, c_iss}) * 12'd8) + {7'b0, x[5:1]});
    reg [11:0] addr_iss;
    always @* begin
        case (layer)
            3'd0: addr_iss = e0;
            3'd1: addr_iss = e1;
            3'd2: addr_iss = e2[11:0];
            3'd3: addr_iss = e3;
            default: addr_iss = 12'd0;
        endcase
    end

    reg signed [28:0] p1_lo;
    reg signed [27:0] p1_hi;
    reg signed [29:0] bq1;
    reg [4:0] c1;
    reg [11:0] a1;
    reg v1;

    // S1: product + bias -> total/clamp
    wire signed [30:0] lo10b = p1_lo + $signed(bq1);
    wire signed [40:0] p_hi_s = {{13{p1_hi[27]}}, p1_hi} <<< 12;
    wire signed [40:0] total = p_hi_s + {{10{lo10b[30]}}, lo10b};
    wire [40:0] ovmask = ~((41'd1 << ({1'b0, sh} + 6'd6)) - 41'd1);
    wire ovf = |($unsigned(total) & ovmask);
    wire neg = total[40];
    wire [40:0] coarse = ($signed(total) >>> (8 * sh[4:3])) & 41'h1FFF;
    wire [5:0] q_c = neg ? 6'd0 : ovf ? 6'd63 : ((coarse >> sh[2:0]) & 6'h3F);

    reg [5:0] q2;
    reg [4:0] c2;
    reg [11:0] a2;
    reg v2;

    reg [5:0] q3;
    reg [4:0] c3;
    reg [11:0] a3;
    reg v3;

    wire [5:0] c3_6 = {1'b0, c3};
    wire c3_valid = c3_6 < cfg_cout;
    reg [5:0] hold [0:31];
    wire [5:0] hold_c3 = hold[c3];
    wire [5:0] pair = (hold_c3 > q3) ? hold_c3 : q3;

    assign dst_rd_en = cfg_pool && row[0] && x[0] && v2 && (c2 < cfg_cout);
    assign dst_rd_bank = (layer == 3'd1) ? 2'd3 : 2'd2;

    always @* begin
        dst_rd_addr = a2;
    end

    wire [5:0] own3 = cfg_pool ? (row[0] ? ((dst_rd_data > pair) ? dst_rd_data : pair) : pair)
                               : q3;
    wire [1:0] bank3 = (layer == 3'd0) ? 2'd2 :
                       (layer == 3'd1) ? 2'd3 :
                       (layer == 3'd2) ? {1'b0, a3[10]} :
                       (layer == 3'd3) ? 2'd2 : 2'd0;

    // ---------------------------------------------------------------- S update (L4)
    reg [15:0] S [0:28];
    integer i;
    assign s_rd_data = S[s_rd_c];

    // ---------------------------------------------------------------- FSM
    wire last_x = ({1'b0, x} == cfg_hw - 7'd1);
    wire last_g = (g == cfg_groups - 3'd1);
    wire [5:0] a_ci_n = (a_k == 4'd8) ? a_ci + 6'd1 : a_ci;
    wire [3:0] a_k_n  = (a_k == 4'd8) ? 4'd0 : a_k + 4'd1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE;
            x <= 6'd0; g <= 3'd0; a_ci <= 6'd0; a_k <= 4'd0; ac_cnt <= 10'd0;
            iss <= 3'd0; flush <= 3'd0; valid_d <= 1'b0; nib_d <= 1'b0;
            src_bank_d <= 2'd0; v1 <= 1'b0; v2 <= 1'b0; v3 <= 1'b0;
            issue_cnt <= 10'd0; pix_p <= 6'd0; codes_p <= 32'd0; valid_p <= 1'b0;
            tap_v <= 1'b0; tap_v_q <= 1'b0; tap_v_p <= 1'b0; wgt_base <= 16'd0;
            dst_we <= 1'b0; dst_addr <= 12'd0; dst_bank <= 2'd0; dst_data <= 6'd0;
            for (i = 0; i < 29; i = i + 1) S[i] <= 16'd0;
        end else begin
            v1 <= 1'b0; v2 <= v1; v3 <= v2;
            pix_p <= pix; codes_p <= wword; valid_p <= valid_d; tap_v_q <= tap_v; tap_v_p <= tap_v;
            dst_we <= 1'b0;
            case (state)
                IDLE: begin
                    if (start) begin
                        if (layer == 3'd4 && row == 6'd0)
                            for (i = 0; i < 29; i = i + 1) S[i] <= 16'd0;
                        x <= 6'd0; g <= 3'd0; a_ci <= 6'd0; a_k <= 4'd0;
                        ac_cnt <= 10'd0; issue_cnt <= 10'd0;
                        iss <= 3'd0; flush <= 3'd0;
                        valid_d <= in_bounds; nib_d <= src_nib; src_bank_d <= src_bank;
                        valid_p <= 1'b0; tap_v <= 1'b0;
                        wgt_base <= layer_base;
                        state <= CLR;
                    end
                end
                CLR: begin
                    a_ci <= a_ci_n;
                    a_k  <= a_k_n;
                    valid_d <= in_bounds;
                    nib_d   <= src_nib;
                    src_bank_d <= src_bank;
                    issue_cnt <= 10'd1;
                    ac_cnt <= 10'd0;
                    valid_p <= 1'b0; tap_v <= 1'b1;
                    state <= ACC;
                end
                ACC: begin
                    if (issue_cnt < ntap) begin
                        a_ci <= a_ci_n;
                        a_k  <= a_k_n;
                        valid_d <= in_bounds;
                        nib_d   <= src_nib;
                        src_bank_d <= src_bank;
                        tap_v <= 1'b1;
                        issue_cnt <= issue_cnt + 10'd1;
                    end else begin
                        valid_d <= 1'b0;
                        tap_v <= 1'b0;
                    end
                    if (tap_v_p) begin
                        if (ac_cnt == ntap - 10'd1) begin
                            state <= DRAIN;
                            iss <= 3'd0;
                            flush <= 3'd0;
                            ac_cnt <= 10'd0;
                            issue_cnt <= 10'd0;
                        end else begin
                            ac_cnt <= ac_cnt + 10'd1;
                        end
                    end
                end
                DRAIN: begin
                    if (iss != 3'd0 || flush == 3'd0) begin
                        // issue stage
                        if (iss < 3'd7 || (iss == 3'd7 && flush == 3'd0)) begin
                            p1_lo <= p_lo_c;
                            p1_hi <= p_hi_c;
                            bq1   <= bq_iss;
                            c1    <= c_iss[4:0];
                            a1    <= addr_iss;
                            v1    <= 1'b1;
                            if (iss == 3'd7) begin
                                iss <= 3'd0;
                                flush <= 3'd1;
                            end else begin
                                iss <= iss + 3'd1;
                            end
                        end
                    end

                    if (v1) begin
                        q2 <= q_c;
                        c2 <= c1;
                        a2 <= a1;
                        v2 <= 1'b1;
                    end

                    if (v2) begin
                        q3 <= q2;
                        c3 <= c2;
                        a3 <= a2;
                        v3 <= 1'b1;
                    end

                    if (v3 && c3_valid) begin
                        if (cfg_pool) begin
                            if (x[0]) begin
                                dst_we   <= 1'b1;
                                dst_data <= own3;
                                dst_addr <= a3;
                                dst_bank <= bank3;
                            end
                        end else if (layer != 3'd4) begin
                            dst_we   <= 1'b1;
                            dst_data <= q3;
                            dst_addr <= a3;
                            dst_bank <= bank3;
                        end
                        if (layer == 3'd4)
                            S[c3] <= S[c3] + {10'b0, q3};
                        if (cfg_pool && x[0] == 1'b0)
                            hold[c3] <= q3;
                    end

                    if (flush != 3'd0) begin
                        if (flush == 3'd3) begin
                            flush <= 3'd0;
                            a_ci <= 6'd0;
                            a_k  <= 4'd0;
                            ac_cnt <= 10'd0;
                            iss <= 3'd0;
                            if (last_g) begin
                                g <= 3'd0;
                                wgt_base <= layer_base;
                                if (last_x) state <= DONE;
                                else begin x <= x + 6'd1; state <= CLR; end
                            end else begin
                                g <= g + 3'd1;
                                wgt_base <= wgt_base + cin9;
                                state <= CLR;
                            end
                        end else begin
                            flush <= flush + 3'd1;
                        end
                    end
                end
                DONE: state <= IDLE;
                default: state <= IDLE;
            endcase
        end
    end

    wire [7:0] mask;
    genvar gi;
    generate
        for (gi = 0; gi < 8; gi = gi + 1) begin : mask_lanes
            assign mask[gi] = (({5'b0, g} * 6'd8 + gi) < {2'b0, cfg_cout});
        end
    endgenerate

    assign busy = (state != IDLE);
    assign done = (state == DONE);

    // ---------------------------------------------------------------- debug
    assign dbg_acc_v      = (state == DRAIN) && (iss == 3'd0) && (flush == 3'd0);
    assign dbg_acc_layer  = layer;
    assign dbg_acc_y      = row;
    assign dbg_acc_x      = x;
    assign dbg_acc_cbase  = {g, 3'b000};
    assign dbg_acc_mask   = mask;
    assign dbg_acc_d0 = acc_flat[23:0];   assign dbg_acc_d1 = acc_flat[47:24];
    assign dbg_acc_d2 = acc_flat[71:48];  assign dbg_acc_d3 = acc_flat[95:72];
    assign dbg_acc_d4 = acc_flat[119:96]; assign dbg_acc_d5 = acc_flat[143:120];
    assign dbg_acc_d6 = acc_flat[167:144]; assign dbg_acc_d7 = acc_flat[191:168];

    assign dbg_q_v     = (state == DRAIN) && v3 && c3_valid &&
                         (!cfg_pool || (x[0] && row[0]));
    assign dbg_q_layer = layer;
    assign dbg_q_c     = c3;
    assign dbg_q_y     = cfg_pool ? {1'b0, row[5:1]} : row;
    assign dbg_q_x     = cfg_pool ? {1'b0, x[5:1]} : x;
    assign dbg_q_data  = own3;
endmodule
