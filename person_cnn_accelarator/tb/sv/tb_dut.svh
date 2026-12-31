// Common DUT hookup for the person_cnn_top iverilog benches.
// Include inside a testbench module: declares ports, helpers and the DUT.
`ifndef TB_DUT_SVH
`define TB_DUT_SVH

    reg  clk, rst_n;
    reg  spi_sck, spi_mosi, spi_cs;
    wire spi_miso, spi_busy, spi_result_ready;
    wire busy, people;

    reg  [4:0]  dbg_s_c;
    wire [15:0] dbg_s_data;
    wire signed [31:0] dbg_D, dbg_acc_fc0, dbg_acc_fc1;
    wire        dbg_acc_v;
    wire [2:0]  dbg_acc_layer;
    wire [5:0]  dbg_acc_y, dbg_acc_x, dbg_acc_cbase;
    wire [7:0]  dbg_acc_mask;
    wire [23:0] dbg_acc_d0, dbg_acc_d1, dbg_acc_d2, dbg_acc_d3;
    wire [23:0] dbg_acc_d4, dbg_acc_d5, dbg_acc_d6, dbg_acc_d7;
    wire        dbg_q_v;
    wire [2:0]  dbg_q_layer;
    wire [4:0]  dbg_q_c;
    wire [5:0]  dbg_q_y, dbg_q_x, dbg_q_data;

    string img;

    `include "tb_common.svh"
    `include "tb_runner.svh"

    person_cnn_top dut (
        .clk(clk), .rst_n(rst_n),
        .spi_sck(spi_sck), .spi_mosi(spi_mosi), .spi_cs(spi_cs),
        .spi_miso(spi_miso),
        .spi_busy(spi_busy), .spi_result_ready(spi_result_ready),
        .busy(busy), .people(people),
        .dbg_s_c(dbg_s_c), .dbg_s_data(dbg_s_data),
        .dbg_D(dbg_D), .dbg_acc_fc0(dbg_acc_fc0), .dbg_acc_fc1(dbg_acc_fc1),
        .dbg_acc_v(dbg_acc_v), .dbg_acc_layer(dbg_acc_layer),
        .dbg_acc_y(dbg_acc_y), .dbg_acc_x(dbg_acc_x),
        .dbg_acc_cbase(dbg_acc_cbase), .dbg_acc_mask(dbg_acc_mask),
        .dbg_acc_d0(dbg_acc_d0), .dbg_acc_d1(dbg_acc_d1),
        .dbg_acc_d2(dbg_acc_d2), .dbg_acc_d3(dbg_acc_d3),
        .dbg_acc_d4(dbg_acc_d4), .dbg_acc_d5(dbg_acc_d5),
        .dbg_acc_d6(dbg_acc_d6), .dbg_acc_d7(dbg_acc_d7),
        .dbg_q_v(dbg_q_v), .dbg_q_layer(dbg_q_layer), .dbg_q_c(dbg_q_c),
        .dbg_q_y(dbg_q_y), .dbg_q_x(dbg_q_x), .dbg_q_data(dbg_q_data)
    );

`endif
