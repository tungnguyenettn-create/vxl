# ESP32 application component (PlatformIO: src_dir = src).
#
# The camera driver is a project component in ../components/esp32_camera and is
# therefore resolved by its component name, "esp32_camera".
idf_component_register(
    SRCS
        "main.c"
        "cnn_proto.c"
        "fpga_spi.c"
        "frame_prep.c"
        "uart_img.c"
        "telemetry.c"
    INCLUDE_DIRS "."
    REQUIRES
        esp_driver_gpio
        esp_driver_spi
        esp_driver_uart
        esp_timer
        esp_wifi
        esp_netif
        esp_event
        esp_http_server
        nvs_flash
        esp32_camera
)
