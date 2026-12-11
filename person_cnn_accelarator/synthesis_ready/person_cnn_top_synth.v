`timescale 1ns/1ps
// Synthesis top: only the pins required by the stream interface.
// Debug/test ports of person_cnn_top stay internal (tied off).
module person_cnn_top_synth (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        input_first,
    input  wire        input_last,
    input  wire        pixel_valid,
    input  wire [3:0]  pixel,
    input  wire [5:0]  pos_x,
    input  wire [5:0]  pos_y,
    output wire        busy,
    output wire        people
);
    person_cnn_top u_cnn (
        .clk(clk), .rst_n(rst_n),
        .input_first(input_first), .input_last(input_last),
        .pixel_valid(pixel_valid), .pixel(pixel),
        .pos_x(pos_x), .pos_y(pos_y),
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
