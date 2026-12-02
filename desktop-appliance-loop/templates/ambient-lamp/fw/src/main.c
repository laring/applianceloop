/* 氛围灯固件 · 硬件层（STM32C011F6，ST HAL）
 * 灯珠数据：TIM3_CH1 输出 PWM，DMA 逐位更新比较值（0/1 的高电平时间由比较值决定），时序由 spec 经 scripts/gen_led_timing.py 换算。
 * 业务逻辑全部在 lib/lit_core。未经实物验证：DMA 请求映射、时序裕量、电平转换后的实际波形均待示波器确认。 */
#include "stm32c0xx_hal.h"
#include "board_pins.h"
#include "lit_core.h"

#define FRAME_MS 20U                                   /* 渲染周期：50 帧/秒 */

TIM_HandleTypeDef htim3;                               /* 供中断文件引用 */
static DMA_HandleTypeDef hdma_tim3_ch1;
static IWDG_HandleTypeDef hiwdg;
static lamp_t lamp;
static uint16_t frame[LAMP_LED_COUNT * 24U + LAMP_RESET_SLOTS];
static volatile uint8_t dma_busy;

void Error_Handler(void)
{
    __disable_irq();
    while (1) { }                                      /* 看门狗将复位 */
}

static void clock_config_48mhz(void)
{
    RCC_OscInitTypeDef osc = {0};
    osc.OscillatorType = RCC_OSCILLATORTYPE_HSI;
    osc.HSIState = RCC_HSI_ON;
    osc.HSIDiv = RCC_HSI_DIV1;
    osc.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
    if (HAL_RCC_OscConfig(&osc) != HAL_OK) Error_Handler();
    RCC_ClkInitTypeDef clk = {0};
    clk.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_PCLK1;
    clk.SYSCLKSource = RCC_SYSCLKSOURCE_HSI;
    clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
    clk.APB1CLKDivider = RCC_HCLK_DIV1;
    if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_1) != HAL_OK) Error_Handler();
}

static void gpio_init(void)
{
    __HAL_RCC_GPIOA_CLK_ENABLE();
    GPIO_InitTypeDef g = {0};
    g.Mode = GPIO_MODE_INPUT; g.Pull = GPIO_PULLUP;    /* 按键：按下接地 */
    g.Pin = PIN_BTN_PIN; HAL_GPIO_Init(PIN_BTN_PORT, &g);
    g.Pin = PIN_MCU_LED_PIN; g.Mode = GPIO_MODE_AF_PP; g.Pull = GPIO_NOPULL;   /* 数据脚：板上有下拉，复位期间保持低 */
    g.Speed = GPIO_SPEED_FREQ_HIGH; g.Alternate = PIN_MCU_LED_AF;
    HAL_GPIO_Init(PIN_MCU_LED_PORT, &g);
}

static void led_driver_init(void)
{
    __HAL_RCC_TIM3_CLK_ENABLE();
    __HAL_RCC_DMA1_CLK_ENABLE();
    htim3.Instance = TIM3;
    htim3.Init.Prescaler = 0;
    htim3.Init.CounterMode = TIM_COUNTERMODE_UP;
    htim3.Init.Period = LAMP_PERIOD_TICKS - 1U;
    htim3.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    htim3.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_PWM_Init(&htim3) != HAL_OK) Error_Handler();
    TIM_OC_InitTypeDef oc = {0};
    oc.OCMode = TIM_OCMODE_PWM1; oc.Pulse = 0; oc.OCPolarity = TIM_OCPOLARITY_HIGH; oc.OCFastMode = TIM_OCFAST_DISABLE;
    if (HAL_TIM_PWM_ConfigChannel(&htim3, &oc, TIM_CHANNEL_1) != HAL_OK) Error_Handler();

    hdma_tim3_ch1.Instance = DMA1_Channel1;
    hdma_tim3_ch1.Init.Request = DMA_REQUEST_TIM3_CH1;
    hdma_tim3_ch1.Init.Direction = DMA_MEMORY_TO_PERIPH;
    hdma_tim3_ch1.Init.PeriphInc = DMA_PINC_DISABLE;
    hdma_tim3_ch1.Init.MemInc = DMA_MINC_ENABLE;
    hdma_tim3_ch1.Init.PeriphDataAlignment = DMA_PDATAALIGN_HALFWORD;
    hdma_tim3_ch1.Init.MemDataAlignment = DMA_MDATAALIGN_HALFWORD;
    hdma_tim3_ch1.Init.Mode = DMA_NORMAL;
    hdma_tim3_ch1.Init.Priority = DMA_PRIORITY_HIGH;
    if (HAL_DMA_Init(&hdma_tim3_ch1) != HAL_OK) Error_Handler();
    __HAL_LINKDMA(&htim3, hdma[TIM_DMA_ID_CC1], hdma_tim3_ch1);
    HAL_NVIC_SetPriority(DMA1_Channel1_IRQn, 0, 0);
    HAL_NVIC_EnableIRQ(DMA1_Channel1_IRQn);
}

void HAL_TIM_PWM_PulseFinishedCallback(TIM_HandleTypeDef *h)
{
    if (h->Instance == TIM3) {
        HAL_TIM_PWM_Stop_DMA(h, TIM_CHANNEL_1);
        dma_busy = 0;
    }
}

static void iwdg_init(void)
{
    hiwdg.Instance = IWDG;
    hiwdg.Init.Prescaler = IWDG_PRESCALER_32;           /* LSI 约 32 kHz / 32 ≈ 1 kHz */
    hiwdg.Init.Window = IWDG_WINDOW_DISABLE;
    hiwdg.Init.Reload = 500;                            /* 约 0.5 s */
    if (HAL_IWDG_Init(&hiwdg) != HAL_OK) Error_Handler();
}

int main(void)
{
    HAL_Init();
    clock_config_48mhz();
    gpio_init();
    led_driver_init();
    lamp_init(&lamp);
    iwdg_init();
    uint32_t last = HAL_GetTick(), since_frame = 0;
    for (;;) {
        uint32_t now = HAL_GetTick(), dt = now - last;
        if (dt == 0U) continue;
        last = now;
        HAL_IWDG_Refresh(&hiwdg);                       /* 仅在系统节拍前进时喂狗 */
        lamp_step(&lamp, dt, HAL_GPIO_ReadPin(PIN_BTN_PORT, PIN_BTN_PIN) == GPIO_PIN_RESET);
        since_frame += dt;
        if (since_frame >= FRAME_MS && !dma_busy) {
            since_frame = 0;
            lamp_render(&lamp);
            size_t n = lamp_encode(&lamp, frame, sizeof frame / sizeof frame[0]);
            if (n) {
                dma_busy = 1;
                if (HAL_TIM_PWM_Start_DMA(&htim3, TIM_CHANNEL_1, (uint32_t *)frame, (uint16_t)n) != HAL_OK) dma_busy = 0;
            }
        }
    }
}
