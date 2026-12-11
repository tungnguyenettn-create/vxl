# PersonCnn FSMD timing constraints (EP4CE6E22C8N, 80 MHz target = 12.5 ns)
create_clock -name clk -period 12.500 [get_ports clk]

# Stream inputs are synchronous to clk; a small setup/hold budget covers the
# external SPI/deserializer flops.
set_input_delay -clock clk -max 3.000 [get_ports {input_first input_last pixel_valid pixel[3:0] pos_x[5:0] pos_y[5:0]}]
set_input_delay -clock clk -min 0.500 [get_ports {input_first input_last pixel_valid pixel[3:0] pos_x[5:0] pos_y[5:0]}]

# Results are registered; leave margin for the downstream SPI serializer.
set_output_delay -clock clk -max 3.000 [get_ports {busy people}]
set_output_delay -clock clk -min 0.500 [get_ports {busy people}]

derive_clock_uncertainty
