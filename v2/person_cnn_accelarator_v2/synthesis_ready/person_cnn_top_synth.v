`timescale 1ns/1ps
// Synthesis top: only the shared SPI pins and the status outputs.
// Debug/test ports of person_cnn_top stay internal (tied off).
module person_cnn_top_synth (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        spi_sck,
    input  wire        spi_mosi,
    input  wire        spi_cs,
    output wire        spi_miso,
    output wire        spi_busy,
    output wire        spi_result_ready,
    output wire        busy,
    output wire        people
);
    person_cnn_top u_cnn (
        .clk(clk), .rst_n(rst_n),
        .spi_sck(spi_sck), .spi_mosi(spi_mosi), .spi_cs(spi_cs),
        .spi_miso(spi_miso), .spi_busy(spi_busy),
        .spi_result_ready(spi_result_ready),
        .busy(busy), .people(people),
        .dbg_s_c(5'd0),
        .dbg_s_data(), .dbg_D(), .dbg_acc_fc0(), .dbg_acc_fc1(),
        .dbg_acc_v(), .dbg_acc_layer(), .dbg_acc_y(), .dbg_acc_x(),
        .dbg_acc_cbase(), .dbg_acc_mask(),
        .dbg_acc_d0(), .dbg_acc_d1(), .dbg_acc_d2(), .dbg_acc_d3(),
        .dbg_acc_d4(), .dbg_acc_d5(), .dbg_acc_d6(), .dbg_acc_d7(),
        .dbg_q_v(), .dbg_q_layer(), .dbg_q_c(), .dbg_q_y(), .dbg_q_x(),
        .dbg_q_data()
    );
endmodule
