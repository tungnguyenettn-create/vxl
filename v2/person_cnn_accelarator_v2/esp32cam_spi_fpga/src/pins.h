/* Pin map: AI-Thinker ESP32-CAM  <->  EP4CE6E22C8 (person_cnn_top_synth).
 *
 * The ESP32-CAM module has almost no free GPIOs: the OV2640 takes 15 pins and
 * the 4-bit SD-card slot takes six more.  With the camera running and the SD
 * card unused, the free pins are:
 *
 *   GPIO  0 : camera XCLK + boot strap     -> used by the camera
 *   GPIO  1 : UART0 TX (USB-TTL adapter)   -> not used
 *   GPIO  2 : SD card DATA0 + strap        -> optional rst_n when SD is unused
 *   GPIO  3 : UART0 RX (USB-TTL adapter)   -> not used
 *   GPIO  4 : SD card DATA1 / flash LED    -> used (MISO input, LED stays off)
 *   GPIO  5 : camera Y2                    -> used by the camera
 *   GPIO  6-11 : SPI flash + PSRAM         -> not available
 *   GPIO 12 : SD card DATA2 + MTDI strap   -> used (spi_result_ready)
 *             (MTDI/strap: must be LOW at boot; this input is idle at reset)
 *   GPIO 13 : SD card DATA3                -> used (CS)
 *   GPIO 14 : SD card CLK                  -> used (SCK)
 *   GPIO 15 : SD card CMD                  -> used (MOSI)  (boot log is enabled)
 *   GPIO 16 : PSRAM chip select (WROVER)   -> NOT usable (breaks PSRAM)
 *   GPIO 18,19,21,22,23,25,26,27,32 : camera -> not available
 *   GPIO 33 : onboard red LED, NOT on the 16-pin header -> not wired
 *   GPIO 34,35,36,39 : input-only, camera Y8/Y9/Y6/Y7 -> not available
 *
 * Link (HSPI / SPI2_HOST through the GPIO matrix, chip select manual):
 *
 *   ESP32 GPIO   direction   FPGA pin (person_cnn.qsf)   RTL signal
 *   -----------  ---------   --------------------------   --------------------
 *   14           out         PIN_38  (J5)                spi_sck
 *   15           out         PIN_39  (J5)                spi_mosi
 *   4            in          PIN_43  (J5)                spi_miso
 *   13           out         PIN_42  (J5)                spi_cs   (shared CS)
 *   12           in          PIN_50  (J5)                spi_result_ready
 *   GND          --          GND                         GND common
 *
 *   Why MISO (not CS) is on GPIO4: GPIO4 also drives the onboard white flash
 *   LED through a transistor (active HIGH).  CSPI CS idles HIGH, so CS on
 *   GPIO4 would keep the LED on between transactions (and while the camera
 *   captures).  As a MISO input, GPIO4 is driven by the FPGA only during the
 *   48-bit readback (spi_result_sender drives miso=0 outside the shift, and
 *   it resets to 0); the LED stays off except a ~20 us flicker per frame.
 *   GPIO4 is a plain input here (the flash LED is never driven by firmware).
 *
 *   spi_busy (PIN_49, J5) is NOT wired: the AI-Thinker 16-pin header has no
 *   free GPIO left for it (IO16 = PSRAM CS, IO33 = red LED only, not on the
 *   header).  The driver polls spi_result_ready only; the RTL does not need
 *   spi_busy to be connected.
 *
 * Cautions
 *   - GPIO13/14/15/4 belong to the SD-card slot: leave the card slot EMPTY.
 *   - GPIO4 also drives the onboard flash LED (active HIGH, via transistor);
 *     it is the MISO input here so the LED is off while idle.
 *   - GPIO33 is the onboard red LED and is not on the header.
 *   - GPIO16 is the PSRAM chip select inside the WROVER module: never drive it.
 *   - GPIO15 (MTDO) prints the ROM boot log on U0TXD at reset; harmless.
 *   - No free pin is left for rst_n once the camera runs and the SD slot is
 *     empty.  Reset the FPGA with its board key (SW11, pin 51) or an external
 *     jumper; optionally set SPICAM_HAVE_FPGA_RST=1 to drive rst_n from GPIO2,
 *     which requires the SD slot to be empty and GPIO2 to stay low at boot.
 *   - GPIO12 (MTDI) is a boot strap: keep it LOW at reset (the FPGA output
 *     spi_result_ready is low after reset; do not add a pull-up).
 *   - VSPI (SPI3) native pins are unusable (GPIO18/19/23 are camera pins), so
 *     the driver uses SPI2_HOST (HSPI) through the GPIO matrix.
 *   - All signals are 3.3 V on both sides: the FPGA bank (J5 / VIOB) must be
 *     powered with 3.3 V, see README.md.
 */
#pragma once

/* ---- OV2640 camera bus (AI-Thinker ESP32-CAM) ------------------------------ */
#define SPICAM_CAM_PWDN    32
#define SPICAM_CAM_RESET   -1
#define SPICAM_CAM_XCLK    0
#define SPICAM_CAM_SIOD    26
#define SPICAM_CAM_SIOC    27
#define SPICAM_CAM_Y9      35
#define SPICAM_CAM_Y8      34
#define SPICAM_CAM_Y7      39
#define SPICAM_CAM_Y6      36
#define SPICAM_CAM_Y5      21
#define SPICAM_CAM_Y4      19
#define SPICAM_CAM_Y3      18
#define SPICAM_CAM_Y2      5
#define SPICAM_CAM_VSYNC   25
#define SPICAM_CAM_HREF    23
#define SPICAM_CAM_PCLK    22

/* ---- SPI link to the FPGA ------------------------------------------------- */
#define PIN_SCK            14
#define PIN_MOSI           15
#define PIN_MISO           4
#define PIN_CS             13
/* No free header pin for spi_busy (GPIO16 is PSRAM CS, GPIO33 not on header).
 * Keep the macro for the log line only; it is never configured as GPIO. */
#define PIN_BUSY           16
#define PIN_READY          12

/* Optional hardware reset of the FPGA.  Disabled by default: GPIO2 is a boot
 * strap (must be low at reset) and belongs to the SD slot.  When enabled the
 * board boots with GPIO2 floating/pulled low and the firmware drives rst_n. */
#define SPICAM_HAVE_FPGA_RST 0
#define PIN_RST            2
