// Optional VCD waveform dump shared by every testbench.
//
// Enabled at run time, not compile time:
//   +WAVE                 turn dumping on
//   +WAVEFILE=<path>      override the default path
//
// Usage inside a testbench module (after the DUT hookup):
//   `include "tb_wave.svh"
//   `TB_WAVE(tb_top, "tb/sv/waves/tb_top.vcd")
//
// iverilog: no extra compile flag; just pass +WAVE.
// Builds with the vlwave-% Makefile target add --trace for this simulator.
`ifndef TB_WAVE_SVH
`define TB_WAVE_SVH

`define TB_WAVE(TOP, DEFAULT) \
    string tb_wave_file; \
    initial begin \
        if ($test$plusargs("WAVE")) begin \
            if (!$value$plusargs("WAVEFILE=%s", tb_wave_file)) \
                tb_wave_file = DEFAULT; \
            $display("[WAVE] dumping %0s", tb_wave_file); \
            $dumpfile(tb_wave_file); \
            $dumpvars(0, TOP); \
        end \
    end

`endif
