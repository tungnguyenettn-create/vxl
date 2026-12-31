IVERILOG ?= iverilog
VVP      ?= vvp
VERILATOR ?= verilator
ROOT     := ../..
RTL      := $(wildcard $(ROOT)/rtl/*.v)
HDRS     := $(wildcard *.svh)
BUILD    := build
VBUILD   := vbuild
IVFLAGS  := -g2012 -I . -Wall
VLFLAGS  := --binary --timing -Wno-fatal -I.
VLWFLAGS := $(VLFLAGS) --trace
ARGS     ?=

TESTS := tb_top tb_phase1 tb_phase2 tb_layer \
         tb_pe_lane tb_requant_pool tb_rx_proto \
         tb_proto_top tb_spi_e2e tb_regress tb_all_golden

.PHONY: all compile clean $(TESTS)

all: compile
compile: $(addprefix $(BUILD)/,$(addsuffix .vvp,$(TESTS)))

$(BUILD)/%.vvp: %.sv $(RTL) $(HDRS)
	@mkdir -p $(BUILD)
	$(IVERILOG) $(IVFLAGS) -o $@ -s $* $(RTL) $<

# Run from the project root so golden_output_mem/ and weight_mem/ resolve.
run-%: $(BUILD)/%.vvp
	cd $(ROOT) && $(VVP) tb/sv/build/$*.vvp $(ARGS)

# Same testbenches through Verilator (much faster than iverilog).
# Builds into vbuild/<tc>/ and runs from the project root.
vl-%: %.sv $(RTL) $(HDRS)
	@mkdir -p $(VBUILD)/$*
	$(VERILATOR) $(VLFLAGS) --top-module $* --Mdir $(VBUILD)/$* -o V$* $(RTL) $<
	cd $(ROOT) && tb/sv/$(VBUILD)/$*/V$* $(ARGS)

# Same, built with --trace and dumping tb/sv/waves/<tc>.vcd by default.
# Override with ARGS="+WAVEFILE=path.vcd ...".
vlwave-%: %.sv $(RTL) $(HDRS)
	@mkdir -p $(VBUILD)/$*-wave waves
	$(VERILATOR) $(VLWFLAGS) --top-module $* --Mdir $(VBUILD)/$*-wave -o V$* $(RTL) $<
	cd $(ROOT) && tb/sv/$(VBUILD)/$*-wave/V$* +WAVE=1 $(ARGS)

pe_lane:        run-tb_pe_lane
requant_pool:   run-tb_requant_pool
rx_proto:       run-tb_rx_proto
top:            run-tb_top
phase1:         run-tb_phase1
phase2:         run-tb_phase2
layer:          run-tb_layer
proto:          run-tb_proto_top
e2e:            run-tb_spi_e2e
regress:        run-tb_regress
all_golden:     run-tb_all_golden

clean:
	rm -rf $(BUILD) $(VBUILD)
