VERILATOR ?= verilator
TOP       := tb_spi_collector_oversample
RTL       := ../../rtl/spi_collector_oversample.v
TB        := tb_spi_collector_oversample.sv
BUILD     := obj_dir

.PHONY: run clean

run:
	$(VERILATOR) --binary --timing -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD) -o V$(TOP) $(RTL) $(TB)
	./$(BUILD)/V$(TOP)

clean:
	rm -rf $(BUILD)

# Waveform build/run: VCD at tb/sv/waves/<tc>.vcd, override with ARGS="+WAVEFILE=..."
ARGS ?=
wave:
	$(VERILATOR) --binary --timing --trace -Wno-fatal --top-module $(TOP) \
		-Mdir obj_wave -o V$(TOP) $(RTL) $(TB)
	cd ../.. && tb/spi_collector_oversample/obj_wave/V$(TOP) +WAVE=1 $(ARGS)
