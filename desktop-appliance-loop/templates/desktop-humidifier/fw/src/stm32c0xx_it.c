#include "stm32c0xx_hal.h"

void NMI_Handler(void)       { for (;;) { } }
void HardFault_Handler(void) { for (;;) { } }
void SVC_Handler(void)       { }
void PendSV_Handler(void)    { }
void SysTick_Handler(void)   { HAL_IncTick(); }
