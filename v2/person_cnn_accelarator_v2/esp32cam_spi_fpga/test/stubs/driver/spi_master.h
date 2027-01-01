#pragma once
#include <stdint.h>
#include <stddef.h>
typedef int spi_host_device_t;
#define SPI2_HOST 1
#define SPI3_HOST 2
typedef enum { SPI_DMA_DISABLED = 0 } spi_dma_chan_t;
typedef struct { int mosi_io_num, miso_io_num, sclk_io_num, quadwp_io_num, quadhd_io_num, max_transfer_sz; } spi_bus_config_t;
typedef struct { int clock_speed_hz; uint8_t mode; int spics_io_num; int queue_size; } spi_device_interface_config_t;
typedef struct spi_device *spi_device_handle_t;
typedef struct {
    size_t length; size_t rxlength;
    const void *tx_buffer; void *rx_buffer;
} spi_transaction_t;
int spi_bus_initialize(spi_host_device_t h, const spi_bus_config_t *c, spi_dma_chan_t dma);
int spi_bus_add_device(spi_host_device_t h, const spi_device_interface_config_t *c, spi_device_handle_t *d);
int spi_device_acquire_bus(spi_device_handle_t d, uint32_t wait);
int spi_device_polling_transmit(spi_device_handle_t d, spi_transaction_t *t);
