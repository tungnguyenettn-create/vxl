`timescale 1ns/1ps
// Source address and padding flag for one 3x3 tap.
// Feature-map layout: word = 8 channels x 6 bit; group stride = H*W, spatial = y*W + x.
module addr_gen (
    input  wire [5:0]  y,
    input  wire [5:0]  x,
    input  wire [6:0]  hw,          // square H = W
    input  wire [2:0]  ky,
    input  wire [2:0]  kx,
    input  wire [5:0]  cin,         // input channel
    input  wire        src_img,     // layer 0 reads the 64x64 image
    output wire        in_bounds,
    output wire [11:0] addr
);
    wire signed [7:0] iy = $signed({2'b00, y}) + $signed({5'b0, ky}) - 8'sd1;
    wire signed [7:0] ix = $signed({2'b00, x}) + $signed({5'b0, kx}) - 8'sd1;
    wire in_y = (iy >= 0) && ($signed({1'b0, iy}) <= $signed({1'b0, hw}) - 9'sd1);
    wire in_x = (ix >= 0) && ($signed({1'b0, ix}) <= $signed({1'b0, hw}) - 9'sd1);
    assign in_bounds = in_y && in_x;

    wire [14:0] hw2 = {8'b0, hw} * {8'b0, hw};
    wire [12:0] spatial = ({7'b0, iy[5:0]} * {6'b0, hw}) + {7'b0, ix[5:0]};
    wire [14:0] gstride = {12'b0, cin[5:3]} * hw2;
    wire [14:0] a = src_img ? {2'b0, spatial} : (gstride + {2'b0, spatial});
    assign addr = a[11:0];
endmodule
