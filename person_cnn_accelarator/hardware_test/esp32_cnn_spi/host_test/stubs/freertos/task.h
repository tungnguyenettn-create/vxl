#pragma once
#include "FreeRTOS.h"
#define pdMS_TO_TICKS(ms) (ms)
void vTaskDelay(uint32_t ticks);   /* implemented by the simulator: ends the run */
