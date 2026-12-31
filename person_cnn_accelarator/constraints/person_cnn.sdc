# PersonCnn FSMD timing constraints (EP4CE6E22C8N, 50 MHz board clock = 20 ns)
create_clock -name clk -period 20.000 [get_ports clk]

# Shared SPI pads are oversampled by clk inside the collector/sender; a small
# setup/hold budget covers the pad and synchronizer flops.
set_input_delay -clock clk -max 3.000 [get_ports {spi_sck spi_mosi spi_cs}]
set_input_delay -clock clk -min 0.500 [get_ports {spi_sck spi_mosi spi_cs}]

# All outputs are registered; leave margin for the downstream pad.
set_output_delay -clock clk -max 3.000 [get_ports {spi_miso spi_busy spi_result_ready busy people}]
set_output_delay -clock clk -min 0.500 [get_ports {spi_miso spi_busy spi_result_ready busy people}]

derive_clock_uncertainty
