# person_cnn_top verification plan

## 1. Block structure

`person_cnn_top` is the fused, single-clock CNN accelerator. It contains:

- `u_spi_rx` `spi_collector_oversample` (RS_LV=0): SPI mode-0 slave,
  oversamples SCK/MOSI/CS, accepts header `8'hA5`, decodes CRC-4 pixel packets
  with position framing, and emits `pixel_valid`/`pixel`, `pos_x`/`pos_y`,
  `hdr_ok`, and error status.
- `u_rx` `rx_buffer`: packs two 4-bit pixels into 9-bit words, writes banks via
  `rx_we0`/`rx_we1`, and raises `frame_ready` at `input_last`.
- `u_sched` `job_sched`: issues 104 convolution row jobs (32 L0, 32 L1, 16 L2,
  16 L3, 8 L4) and one `fc_start`.
- `u_lcfg` `layer_cfg`: constant `cin`/`cout`/`hw`/`groups`/`pool` per layer.
- `u_conv` `conv_layer`: row-based fused convolution, requantization, and
  pooling; it instantiates `weight_rom`, `bn_rom`, `pe_array`, and `pe_lane`
  internally and exposes `dbg_acc_*`/`dbg_q_*` taps.
- `u_b0`, `u_b1`, `u_b2` `mem_bank6` (1024 x 9): phase 1 image/L0 ring and
  phase 2 L2/L3 rings; `u_t1` `mem_t1` (4096 x 6) holds T1 = L1 pooled output.
- `u_fc` `gap_fc`: 29-tap GAP+FC classifier and threshold.
- `u_spi_tx` `spi_result_sender` (RS_LV=0): one-shot 48-bit readback
  `{result[31:0], person, frame_err, 6'b0, crc8[7:0]}` on the shared CS.

Top FSM `tstate [2:0]`:
`T_IDLE=0` (wait for header), `T_RX=1` (accept 4096 packets; a repeated header
restarts the frame), `T_RUN=2` (compute), `T_DEC=3` (register `people`, pulse
`result_valid_ff` one cycle later), `T_RES=4` (serve one 48-bit readback),
`T_GAP=5` (100 clocks with all input refused; `gap_cnt [6:0]` counts to 99).
`busy = (tstate == T_RUN) || (tstate == T_DEC)`; `spi_busy` is its registered
copy. `frame_err_ff` is sticky per frame: cleared on `spi_frame_start`, set by
any collector error pulse during `T_IDLE`/`T_RX`. Reset is synchronous
active-low as coded; `tstate` returns to `T_IDLE` and `people` to 0.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | 50 MHz system clock |
| `rst_n` | 1 | input | Synchronous active-low reset |
| `spi_sck` | 1 | input | SPI clock, mode 0 |
| `spi_mosi` | 1 | input | SPI image header and pixel data |
| `spi_cs` | 1 | input | Shared active-low chip select for upload and readback |
| `dbg_s_c` | `[4:0]` | input | Debug source index for `dbg_s_data`; ignored while `fc_running` |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `spi_miso` | 1 | output | SPI readback data |
| `spi_busy` | 1 | output reg | Registered copy of `busy`; falling edge is the result interrupt |
| `spi_result_ready` | 1 | output | 48-bit packet available; cleared by a complete read |
| `busy` | 1 | output | High in `T_RUN`/`T_DEC` |
| `people` | 1 | output reg | Classification decision, latched in `T_DEC` |
| `dbg_s_data` | `[15:0]` | output | S-vector activation at `dbg_s_c` (or `fc_s_c`) |
| `dbg_D` | signed `[31:0]` | output | `acc_fc1 - acc_fc0` |
| `dbg_acc_fc0` | signed `[31:0]` | output | Class-0 accumulator |
| `dbg_acc_fc1` | signed `[31:0]` | output | Class-1 accumulator |
| `dbg_acc_v` | 1 | output | Convolution accumulator tap valid |
| `dbg_acc_layer` | `[2:0]` | output | Tap layer |
| `dbg_acc_y` | `[5:0]` | output | Tap row |
| `dbg_acc_x` | `[5:0]` | output | Tap column |
| `dbg_acc_cbase` | `[5:0]` | output | Tap channel base (8-lane group) |
| `dbg_acc_mask` | `[7:0]` | output | Valid-lane mask for the tap |
| `dbg_acc_d0` .. `dbg_acc_d7` | `[23:0]` each | output | Eight lane accumulators |
| `dbg_q_v` | 1 | output | Quantized-output tap valid |
| `dbg_q_layer` | `[2:0]` | output | Quantized tap layer |
| `dbg_q_c` | `[4:0]` | output | Quantized tap channel |
| `dbg_q_y` | `[5:0]` | output | Quantized tap row |
| `dbg_q_x` | `[5:0]` | output | Quantized tap column |
| `dbg_q_data` | `[5:0]` | output | Quantized activation value |

## 4. Testbench and helper functions

All benches are under `tb/sv/`, compile `../../rtl/*.v`, and run from the
project root so `golden_output_mem/`, `weight_mem/`, and `rom_packed/` resolve.

| Testbench | Purpose / key lines |
|-----------|---------------------|
| `tb/sv/tb_top.sv` | Full network, mask `5'h1F`, 800k limit; `+IMG` at :12, `run_top` at :13, cycle check :16-18 |
| `tb/sv/tb_phase1.sv` | Phase 1 only, mask `6'h03` (:13) |
| `tb/sv/tb_phase2.sv` | Phase 2 only, mask `6'h1C` (:13) |
| `tb/sv/tb_layer.sv` | `+LAYER=0..4` selects one mask bit (:16-17) |
| `tb/sv/tb_proto_top.sv` | Two frames, `send_image` :38, `wait_busy_high` :46, `read_result` :60, frames :100-128 |
| `tb/sv/tb_spi_e2e.sv` | `check` :21, `spi_bits` :34, `send_frame` :54, `read48_raw` :89, `read48_abort` :110, `decode` :132; scenarios A0-H :178-309 |
| `tb/sv/tb_regress.sv` | `tb/image_list.txt` sweep; `+START`/`+N`/`+KIND` :20-22, `run_top` :41, 800k/pred fail :46, full-tap rerun :50 |
| `tb/sv/tb_all_golden.sv` | Full sweep; `spi_wait_busy_low` :71, `spi_read_result` :85, `run_spi` :109, `+SPI_ALL` :136, SPI schedule :203-214, coverage :225-247 |

Shared helpers:

- `tb/sv/tb_common.svh`: layer dims `L_C`/`L_H`/`L_W`/`L_OH` (:8-31), `crc4`
  (:55), `crc8` (:72), `mk_packet` (:88).
- `tb/sv/tb_runner.svh`: `report_mismatch` (:39), `load_layer_golden` (:59),
  `sample_taps_mask` (:73), `tick` (:128), `spi_send_bits` (:137), `run_top`
  (:158; header :188, 4096 packets :189, busy wait :197, FC checks :215-230,
  S-vector check :232-238, coverage accounting :240-252).
- `tb/sv/tb_dut.svh:30` instantiates the DUT; `tb/sv/tb_wave.svh:16` defines
  `TB_WAVE`. `tb/person_cnn_spi/tb_person_cnn_spi.sv` is a pre-existing
  SPI-level bench outside this `tb/sv` project.

Helpers to add: exact-threshold injection (no image has `D=2688`/`2689`; the
nearest are `rnd0795` 2656 and `img0353` 2880) and a reset-during-compute task
that asserts `rst_n=0` while `busy=1` and checks a clean restart.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| T01 | implemented | Reset low for 4-10 clocks, release; observe pins (`tb_proto_top.sv:77-98`) | `busy=0`, `spi_busy=0`, `spi_result_ready=0`, `people=0` | Reset/idle |
| T02 | implemented | `tb_top +IMG=img0000`, mask `0x1F` | `D=3200` (`0x00000C80`), `people=1`, `acc_fc0=-14976`, `acc_fc1=-11776`; all taps match; `cycles<800000` | Clean 4096-packet frame |
| T03 | implemented | `tb_phase1 +IMG=img0000`, mask `0x03` | All L0/L1 acc and q taps match golden; `R_missing=0` | Phase-1 tap coverage |
| T04 | implemented | `tb_phase2 +IMG=img0000`, mask `0x1C` | All L2/L3/L4 acc and q taps match golden; `R_missing=0` | Phase-2 tap coverage |
| T05 | implemented | `tb_layer +IMG=img0000 +LAYER=0..4` | Per-layer full-tap match; `R_missing=0` | Per-layer isolation |
| T06 | implemented | Send header `8'h5A` plus 4096 packets (`tb_spi_e2e.sv:202-216`) | `busy=0`, no `spi_result_ready`; a following `0xA5` frame produces `D=exp`, `frame_err=0`, valid CRC | Bad header refused |
| T07 | implemented | Drop first pixel (`tb_spi_e2e.sv:218-233`) | Frame completes with `frame_err=1`; clean retransmit gives `D=exp` and `frame_err=0` | Lost first packet |
| T08 | implemented | Drop packet index 1000 (`tb_spi_e2e.sv:235-250`) | `frame_err=1`; clean retransmit matches | Lost middle packet |
| T09 | implemented | Drop last packet; re-send header + frame (`tb_spi_e2e.sv:252-264`) | No result from the incomplete frame; repeated header resyncs; resync result matches with `frame_err=0` | Lost last packet, header resync |
| T10 | implemented | After `busy` rises, send header plus 8-10 packets (`tb_spi_e2e.sv:266-277`, `tb_proto_top.sv:111-128`) | Injected packets ignored; result still `D=exp`, `frame_err=0` | Burst during compute |
| T11 | implemented | Clean frame, read 48 bits, then read again (`tb_spi_e2e.sv:185-200`) | First read: valid CRC, `result=exp`, `person=exp`, `frame_err=0`; second read all zero; `spi_result_ready=0` after the first complete read | One-shot readback, second read zero |
| T12 | implemented | Start a read and abort after 10 bits, then re-read (`tb_spi_e2e.sv:300-309`) | `spi_result_ready` stays set; retry returns the same valid 48-bit packet | Aborted readback |
| T13 | implemented | Check CRC-8 on every readback (`tb_all_golden.sv:104`, `tb_spi_e2e.sv:132-139`) | `crc8({result,person,frame_err,6'b0}) == rw[7:0]`; all-zero readback (A0) fails CRC | CRC-8 |
| T14 | implemented | Image sweep compares `people` to `D>2688` (`tb_all_golden.sv:174`, `tb_proto_top.sv:127`) | Strict threshold holds for all images; `img0000` (3200) is 1, `img0001` (-77760) and `corner0` (-48992) are 0 | People threshold 2688 |
| T15 | implemented | `tb_top` / `tb_regress` measure inference cycles (`tb_top.sv:16-18`, `tb_regress.sv:46`) | PASS only if `cycles < 800000`; `tb_regress` treats `>=800000` as a failure | 800k cycle limit |
| T16 | implemented | `run_top` tap sampling with layer masks (`tb_runner.svh:240-249`) | Per enabled layer, `acc_hits` equals `L_C*L_H*L_W` and `q_hits` equals `L_C*L_OH*L_OW`; `R_missing=0` | Tap coverage per layer |
| T17 | implemented | `tb_regress` over `tb/image_list.txt` with `+START`/`+N`/`+KIND` | Every selected image matches its `image_list` `D` and `people`, and cycles < 800k | Multi-image regression |
| T18 | implemented | Two frames A/B (`img0000`, `img0001`) with readback between (`tb_proto_top.sv:100-128`) | A: `D=3200`, people 1; B: `D=-77760`, people 0; `busy=0` after each | Two-frame back-to-back |
| T19 | implemented | Full sweep plus SPI readback on corners and every 128th image (`tb_all_golden.sv:203-214`) | `res_crc_ok`, `res_result=image_list D`, `res_person=image_list people`, `res_ferr=0` | SPI readback end-to-end |
| T20 | implemented | Header during `T_RES`, frame inside `T_GAP`, frame after 100 clocks (`tb_spi_e2e.sv:279-298`) | Header does not clear `spi_result_ready`; a frame inside the guard is refused; the frame after the guard completes | 100-clk guard |
| T21 | planned | Sweep a golden `D` exactly 2688 and 2689 (needs new vector or injection) | `people=0` at 2688, `1` at 2689 | Exact threshold boundary |
| T22 | planned | Assert `rst_n=0` while `busy=1`; release and send a new frame | `tstate` returns to `T_IDLE`; stale result is discarded; new frame produces the correct `D` | Reset during compute |
| T23 | planned | Corrupt one pixel packet's CRC-4 at the top level; complete the frame | `frame_err=1`; no hang; clean retransmit returns `frame_err=0` | Bad CRC-4 packet at IP level |
| T24 | planned | Send a second frame immediately after `T_GAP` expires, with no idle padding | Second frame accepted and classified correctly | Minimum inter-frame gap |

Concrete golden values: `tb/spi_e2e` defaults to `+IMG=corner0`, whose
`corner0_fc.mem` gives `D=-48992` (`acc_fc0=17440`, `acc_fc1=-31552`) and
`people=0`. Full tap counts are L0 32768, L1 16384, L2 5888, L3 7936, L4 1856
acc taps; q taps are L0 8192, L1 4096, L2 5888, L3 1984, L4 1856.

## 6. Corner cases

- Repeated header during `T_RX`: `spi_hdr_ok` restarts the frame and clears
  `frame_err_ff`; this is the only resync mechanism and must be tested (T09).
- Lost last packet: `frame_ready` never rises, so the top stays in `T_RX`; a
  timeout alone is not a failure unless `spi_result_ready` appears.
- Sticky `frame_err_ff`: any error pulse during receive invalidates readback
  until the next header; a missed clear would poison the next frame (T06-T10).
- `spi_result_ready` stays asserted across an aborted read and across a header
  in `T_RES`; only a complete 48-bit transaction clears it (T11, T12, T20).
- The 100-clock `T_GAP` refuses all input; accepting a frame early would
  truncate the readback window (T20).
- `busy` includes `T_DEC`; the falling edge used as the result interrupt must
  not occur before `people` is latched.
- Overlapping `rx_buffer` writes and `conv_layer` reads use one shared bank read
  port; the phase mux (`rx_phase`) selects the RX address. An RX/compute phase
  overlap is architecturally excluded, so top-level tests must not inject
  packets late in `T_RX` and expect them to be computed.
- `weight_rom`/`bn_rom`/`mem_bank6`/`mem_t1` have no reset; X before the first
  write or `$readmemh` is expected, not a DUT failure.
- `people` is strict `D > 2688`; the exact boundary is not covered by any
  existing image (T21). Tap comparators fire only when the debug valid and
  layer mask allow, so `R_missing=0` is the completeness criterion.

## 7. Waveform debug

```sh
cd tb/sv && make vlwave-tb_top ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_top.vcd
cd tb/sv && make vlwave-tb_top ARGS="+IMG=img0000 +WAVEFILE=/tmp/top.vcd"
cd tb/sv && make vlwave-tb_layer ARGS="+IMG=img0000 +LAYER=3"
cd tb/sv && make vlwave-tb_spi_e2e ARGS="+IMG=corner0"
```

The dump macro is `tb/sv/tb_wave.svh:16` (`TB_WAVE`): `+WAVE` enables dumping,
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Top-level VCDs
are large because they span 4096 packets and the whole network; prefer
`img0000`, `tb_layer` with one layer, or the SPI benches. `vlwave-%`
(`tb/sv/Makefile:40`) adds Verilator `--trace`; `run-%` uses the iverilog
`$dumpvars` path.

## 8. Coverage status

Covered today: full-network taps for all five layers (T02-T05, T16), clean and
two-frame operation (T02, T18), `tb/image_list.txt` regression (T17), the 800k
cycle limit (T15), one-shot/aborted readback (T11, T12), CRC-8 (T13), bad
header and lost first/middle/last packet handling with header resync
(T06-T09), bursts during compute and the 100-clock guard (T10, T20), the people
comparison across the sweep (T14), and SPI readback end-to-end (T19).

Missing: exact `D=2688`/`2689` threshold (T21), reset during compute (T22),
top-level bad-CRC-4 injection (T23), minimum inter-frame gap (T24), and
dedicated unit benches for `mem_bank6`, `mem_t1`, `weight_rom`, `bn_rom`,
`job_sched`, and `gap_fc` (covered only indirectly). There is no
assertion-based checker; all checks are procedural compares against
`golden_output_mem/`.

Exit criteria: all implemented tests report `[FINISH] PASS`; planned T21-T24
and the six unit benches pass; no `R_missing`, no tap mismatch, and every
selected image stays under 800000 cycles.
