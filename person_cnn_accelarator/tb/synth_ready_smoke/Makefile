VERILATOR ?= verilator
TOP       := person_cnn_top_synth
RTL_FILES := $(wildcard ../../synthesis_ready/*.v)
BUILD     := obj

.PHONY: run clean

run:
	$(VERILATOR) --cc --exe --build -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD) -o Vsmoke $(RTL_FILES) smoke.cpp
	cd ../../synthesis_ready && ../tb/synth_ready_smoke/$(BUILD)/Vsmoke

clean:
	rm -rf $(BUILD)
