#pragma once
#include <stdint.h>
#include <stddef.h>
#include "esp_attr.h"
#include "esp_log.h"
typedef int spi_host_device_t;
#define SPI2_HOST 1
#define SPI3_HOST 2
#define SPI_DMA_DISABLED 0
#define SPI_TRANS_USE_TXDATA (1u << 3)
typedef struct { int mosi_io_num, miso_io_num, sclk_io_num, quadwp_io_num, quadhd_io_num, max_transfer_sz; } spi_bus_config_t;
typedef struct { int clock_speed_hz; uint8_t mode; int spics_io_num; int queue_size; } spi_device_interface_config_t;
typedef struct spi_device *spi_device_handle_t;
typedef struct {
    uint32_t flags; size_t length; size_t rxlength;
    union { const void *tx_buffer; uint8_t tx_data[4]; };
    union { void *rx_buffer; uint8_t rx_data[4]; };
} spi_transaction_t;
esp_err_t spi_bus_initialize(spi_host_device_t h, const spi_bus_config_t *c, int dma);
esp_err_t spi_bus_add_device(spi_host_device_t h, const spi_device_interface_config_t *c, spi_device_handle_t *d);
esp_err_t spi_device_acquire_bus(spi_device_handle_t d, uint32_t wait);
esp_err_t spi_device_polling_transmit(spi_device_handle_t d, spi_transaction_t *t);
