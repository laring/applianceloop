#include "stm32c0xx_hal.h"

extern TIM_HandleTypeDef htim14;

void NMI_Handler(void)        { while (1) { } }
void HardFault_Handler(void)  { while (1) { } }   /* 看门狗将复位；FAN_EN 须有外部默认关断电平 */
void SVC_Handler(void)        { }
void PendSV_Handler(void)     { }
void SysTick_Handler(void)    { HAL_IncTick(); }
void TIM14_IRQHandler(void)   { HAL_TIM_IRQHandler(&htim14); }
