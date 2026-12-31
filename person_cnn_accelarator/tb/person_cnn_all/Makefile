VERILATOR ?= verilator
TOP       := person_cnn_top
RTL_FILES := $(wildcard ../../rtl/*.v)
SRC       := tb_all_golden.cpp
BUILD     := obj
COVBUILD  := obj_cov

.PHONY: run coverage clean

run:
	$(VERILATOR) --cc --exe --build -Wno-fatal --top-module $(TOP) \
		-Mdir $(BUILD) -o Vall $(RTL_FILES) $(SRC)
	cd ../.. && ./tb/person_cnn_all/$(BUILD)/Vall

coverage:
	$(VERILATOR) --cc --exe --build --coverage -Wno-fatal --top-module $(TOP) \
		-Mdir $(COVBUILD) -o Vallcov $(RTL_FILES) $(SRC)
	cd ../.. && ./tb/person_cnn_all/$(COVBUILD)/Vallcov
	verilator_coverage --annotate tb/person_cnn_all/coverage_annotated coverage.dat

clean:
	rm -rf $(BUILD) $(COVBUILD) coverage.dat tb/person_cnn_all/coverage_annotated
