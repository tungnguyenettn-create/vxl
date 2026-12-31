VERILATOR ?= verilator
RTL       := ../../rtl/spi_result_sender.v
SV_TB     := tb_spi_result_sender.sv
CPP_TB    := tb_spi_result_sender.cpp
BUILD_SV  := obj_sv
BUILD_CPP := obj_cpp
TOP       := tb_spi_result_sender

.PHONY: all sv cpp clean

all: sv cpp

sv:
	$(VERILATOR) --binary --timing -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD_SV) -o V$(TOP) $(RTL) $(SV_TB)
	./$(BUILD_SV)/V$(TOP)

cpp:
	$(VERILATOR) --cc --exe --build -Wno-fatal --top-module spi_result_sender \
		-Mdir $(BUILD_CPP) $(RTL) $(CPP_TB)
	./$(BUILD_CPP)/Vspi_result_sender

clean:
	rm -rf $(BUILD_SV) $(BUILD_CPP)

# Waveform build/run: VCD at tb/sv/waves/<tc>.vcd, override with ARGS="+WAVEFILE=..."
ARGS ?=
wave:
	$(VERILATOR) --binary --timing --trace -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD_SV)_wave -o V$(TOP) $(RTL) $(SV_TB)
	cd ../.. && tb/spi_result_sender/$(BUILD_SV)_wave/V$(TOP) +WAVE=1 $(ARGS)
