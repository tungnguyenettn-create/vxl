#include <stdint.h>
#pragma once
typedef enum { GPIO_MODE_INPUT = 1, GPIO_MODE_OUTPUT = 2 } gpio_mode_t;
typedef enum { GPIO_PULLDOWN_ONLY = 2 } gpio_pull_mode_t;
int gpio_reset_pin(int pin);
int gpio_set_level(int pin, uint32_t level);
int gpio_get_level(int pin);
int gpio_set_direction(int pin, gpio_mode_t m);
int gpio_set_pull_mode(int pin, gpio_pull_mode_t m);
