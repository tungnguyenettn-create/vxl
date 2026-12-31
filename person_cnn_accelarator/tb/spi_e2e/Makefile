VERILATOR ?= verilator
TOP       := person_cnn_top
RTL_FILES := $(wildcard ../../rtl/*.v)
BUILD     := obj
IMG       ?= corner0

.PHONY: run clean

run:
	$(VERILATOR) --cc --exe --build -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD) -o Ve2e $(RTL_FILES) tb_spi_e2e.cpp
	cd ../.. && ./tb/spi_e2e/$(BUILD)/Ve2e +IMG=$(IMG)

clean:
	rm -rf $(BUILD)
