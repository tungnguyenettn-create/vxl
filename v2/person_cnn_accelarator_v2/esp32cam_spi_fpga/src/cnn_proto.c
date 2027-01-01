/* Out-of-line instantiations so cnn_proto.h can be used from any unit and the
 * linker keeps exactly one copy of the CRC routines. */
#include "cnn_proto.h"

const char *cnn_proto_version(void)
{
    return "person_cnn_top v2 SPI protocol (header 0xA5, 32-bit pixel packets, 48-bit readback)";
}
