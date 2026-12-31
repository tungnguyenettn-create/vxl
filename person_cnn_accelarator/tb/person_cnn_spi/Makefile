VERILATOR ?= verilator
TOP       := tb_person_cnn_spi
RTL_FILES := $(wildcard ../../rtl/*.v)
BUILD     := obj

.PHONY: run clean

run:
	$(VERILATOR) --binary --timing -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD) -o Vtb $(RTL_FILES) tb_person_cnn_spi.sv
	cd ../.. && ./tb/person_cnn_spi/$(BUILD)/Vtb

clean:
	rm -rf $(BUILD)
