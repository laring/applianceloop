#include "stm32c0xx_hal.h"

void NMI_Handler(void)        { while (1) { } }
void HardFault_Handler(void)  { while (1) { } }   /* 看门狗将复位；MIST_EN 有外部下拉保证默认关断 */
void SVC_Handler(void)        { }
void PendSV_Handler(void)     { }
void SysTick_Handler(void)    { HAL_IncTick(); }
