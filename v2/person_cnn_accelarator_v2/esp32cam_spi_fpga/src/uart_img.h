/* Text+raw UART protocol used by tools/uart_img.py to drive the FPAG without
 * the camera (UART0, the same port as the log, 115200 8N1).
 *
 * Host -> board, one line:
 *     SPICAM RUN <nbytes> <crc32-hex> <w> <h>\n
 * followed by exactly <nbytes> bytes of 8-bit greyscale, row major.
 *   - nbytes = 4096 with w = h = 64: the image is used as is (identity resize)
 *   - nbytes = w*h for other sizes: the Pillow-identical resize runs first
 * Board -> host, one line:
 *     SPICAM D <value> <0|1> <crc_err> <frame_err>\n
 *
 * A line starting with "SPICAM " is only consumed when it is the first line
 * after boot or after a previous RUN; anything else is ignored.
 */
#pragma once

#include <stdbool.h>
#include "cnn_proto.h"

/* Install the UART0 driver once (app_main calls it before the loop). */
void uart_img_init(void);

/* Poll UART0 for one "SPICAM RUN" request and execute it on the FPGA.
 * Returns true when a request was received and answered. */
bool uart_img_poll_once(void);

/* Human readable log line at boot describing the supported requests. */
void uart_img_banner(void);
