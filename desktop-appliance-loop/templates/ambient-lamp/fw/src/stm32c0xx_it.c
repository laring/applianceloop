#include "stm32c0xx_hal.h"

extern TIM_HandleTypeDef htim3;

void NMI_Handler(void)        { while (1) { } }
void HardFault_Handler(void)  { while (1) { } }   /* 看门狗将复位 */
void SVC_Handler(void)        { }
void PendSV_Handler(void)     { }
void SysTick_Handler(void)    { HAL_IncTick(); }
void DMA1_Channel1_IRQHandler(void) { HAL_DMA_IRQHandler(htim3.hdma[TIM_DMA_ID_CC1]); }
