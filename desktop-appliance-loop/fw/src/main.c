/* lit 桌面风扇固件 · 硬件层（STM32C011F6，ST HAL）
 * 业务逻辑全部在 lib/lit_core；这里只做时钟、外设与引脚的搭建。
 * 引脚由 scripts/gen_pins.py 生成的 board_pins.h 提供。
 * 未经实物验证：占空比极性、FAN_EN 极性、LED 极性均为假设，见下方宏。 */
#include "stm32c0xx_hal.h"
#include "board_pins.h"
#include "lit_core.h"

/* ---- 待数据表/原理图核对的极性假设 ---- */
#define FAN_EN_ACTIVE_LEVEL   GPIO_PIN_SET     /* TPS2051C 使能高有效（TI 数据表已核对） */
#define LED_ACTIVE_LEVEL      GPIO_PIN_SET     /* LED 接法：假设高电平点亮——待原理图确定 */
#define SYSCLK_HZ             48000000U
#define PWM_PERIOD_TICKS      LIT_PWM_PERIOD_TICKS   /* 由 spec 的 pwm_freq_hz 经 scripts/gen_pins.py 换算 */

static TIM_HandleTypeDef  htim3;     /* FAN_PWM：TIM3_CH1 */
TIM_HandleTypeDef         htim14;    /* FAN_TACH：TIM14_CH1，ISR 在 stm32c0xx_it.c */
static IWDG_HandleTypeDef hiwdg;
static lit_core_t         core;
static volatile uint32_t  g_tach_pulses;

static void fan_off_now(void)
{
    HAL_GPIO_WritePin(PIN_FAN_EN_PORT, PIN_FAN_EN_PIN,
                      FAN_EN_ACTIVE_LEVEL == GPIO_PIN_SET ? GPIO_PIN_RESET : GPIO_PIN_SET);
}

void Error_Handler(void)
{
    __disable_irq();
    fan_off_now();
    while (1) { }                    /* 看门狗（若已启动）会复位 */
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

    /* 输出先置安全态再配置为输出：风扇关、LED 灭 */
    fan_off_now();
    HAL_GPIO_WritePin(PIN_LED_PORT, PIN_LED_PIN,
                      LED_ACTIVE_LEVEL == GPIO_PIN_SET ? GPIO_PIN_RESET : GPIO_PIN_SET);
    g.Mode = GPIO_MODE_OUTPUT_PP; g.Pull = GPIO_NOPULL; g.Speed = GPIO_SPEED_FREQ_LOW;
    g.Pin = PIN_FAN_EN_PIN; HAL_GPIO_Init(PIN_FAN_EN_PORT, &g);
    g.Pin = PIN_LED_PIN;    HAL_GPIO_Init(PIN_LED_PORT, &g);

    g.Mode = GPIO_MODE_INPUT; g.Pull = GPIO_PULLUP;      /* 按键：按下接地 */
    g.Pin = PIN_BTN_PIN;     HAL_GPIO_Init(PIN_BTN_PORT, &g);
    g.Pull = GPIO_NOPULL;                                /* FAULT_N：板上外部上拉 */
    g.Pin = PIN_FAULT_N_PIN; HAL_GPIO_Init(PIN_FAULT_N_PORT, &g);
}

static void pwm_init(void)
{
    __HAL_RCC_TIM3_CLK_ENABLE();
    GPIO_InitTypeDef g = {0};
    g.Pin = PIN_FAN_PWM_PIN; g.Mode = GPIO_MODE_AF_PP; g.Pull = GPIO_NOPULL;
    g.Speed = GPIO_SPEED_FREQ_LOW; g.Alternate = PIN_FAN_PWM_AF;
    HAL_GPIO_Init(PIN_FAN_PWM_PORT, &g);

    htim3.Instance = TIM3;
    htim3.Init.Prescaler = LIT_PWM_PSC;
    htim3.Init.CounterMode = TIM_COUNTERMODE_UP;
    htim3.Init.Period = PWM_PERIOD_TICKS - 1U;
    htim3.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    htim3.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_PWM_Init(&htim3) != HAL_OK) Error_Handler();

    TIM_OC_InitTypeDef oc = {0};
    oc.OCMode = TIM_OCMODE_PWM1;
    oc.Pulse = 0;                                       /* 初始占空比 0 */
    oc.OCPolarity = TIM_OCPOLARITY_HIGH;                /* 高电平占比 = 占空比，假设风扇如此——待核对 */
    oc.OCFastMode = TIM_OCFAST_DISABLE;
    if (HAL_TIM_PWM_ConfigChannel(&htim3, &oc, TIM_CHANNEL_1) != HAL_OK) Error_Handler();
    if (HAL_TIM_PWM_Start(&htim3, TIM_CHANNEL_1) != HAL_OK) Error_Handler();
}

static void tach_init(void)
{
    __HAL_RCC_TIM14_CLK_ENABLE();
    GPIO_InitTypeDef g = {0};
    g.Pin = PIN_FAN_TACH_PIN; g.Mode = GPIO_MODE_AF_PP; g.Pull = GPIO_NOPULL;   /* 板上 10k 上拉到 3V3 */
    g.Speed = GPIO_SPEED_FREQ_LOW; g.Alternate = PIN_FAN_TACH_AF;
    HAL_GPIO_Init(PIN_FAN_TACH_PORT, &g);

    htim14.Instance = TIM14;
    htim14.Init.Prescaler = (SYSCLK_HZ / 1000000U) - 1U;   /* 1 MHz 计数 */
    htim14.Init.CounterMode = TIM_COUNTERMODE_UP;
    htim14.Init.Period = 0xFFFFU;
    htim14.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    htim14.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;
    if (HAL_TIM_IC_Init(&htim14) != HAL_OK) Error_Handler();

    TIM_IC_InitTypeDef ic = {0};
    ic.ICPolarity = TIM_ICPOLARITY_FALLING;
    ic.ICSelection = TIM_ICSELECTION_DIRECTTI;
    ic.ICPrescaler = TIM_ICPSC_DIV1;
    ic.ICFilter = 0x4U;                                  /* 轻度数字滤波，抑制毛刺 */
    if (HAL_TIM_IC_ConfigChannel(&htim14, &ic, TIM_CHANNEL_1) != HAL_OK) Error_Handler();

    HAL_NVIC_SetPriority(TIM14_IRQn, 1, 0);
    HAL_NVIC_EnableIRQ(TIM14_IRQn);
    if (HAL_TIM_IC_Start_IT(&htim14, TIM_CHANNEL_1) != HAL_OK) Error_Handler();
}

void HAL_TIM_IC_CaptureCallback(TIM_HandleTypeDef *h)
{
    if (h->Instance == TIM14) g_tach_pulses++;
}

static void iwdg_init(void)
{
    hiwdg.Instance = IWDG;
    hiwdg.Init.Prescaler = IWDG_PRESCALER_32;            /* LSI 约 32 kHz / 32 ≈ 1 kHz */
    hiwdg.Init.Window = IWDG_WINDOW_DISABLE;
    hiwdg.Init.Reload = 500;                             /* 约 0.5 s，须在主循环中喂狗 */
    if (HAL_IWDG_Init(&hiwdg) != HAL_OK) Error_Handler();
}

int main(void)
{
    HAL_Init();
    clock_config_48mhz();
    gpio_init();
    pwm_init();
    tach_init();
    lit_core_init(&core);
    iwdg_init();

    uint32_t last = HAL_GetTick();
    for (;;) {
        uint32_t now = HAL_GetTick();
        uint32_t dt = now - last;
        if (dt == 0U) continue;
        last = now;
        HAL_IWDG_Refresh(&hiwdg);                        /* 仅在系统节拍前进时喂狗 */

        lit_inputs_t in;
        in.button_raw = (HAL_GPIO_ReadPin(PIN_BTN_PORT, PIN_BTN_PIN) == GPIO_PIN_RESET);
        in.fault_n    = (HAL_GPIO_ReadPin(PIN_FAULT_N_PORT, PIN_FAULT_N_PIN) == GPIO_PIN_SET);
        __disable_irq();
        uint32_t p = g_tach_pulses; g_tach_pulses = 0;
        __enable_irq();
        in.tach_pulses = (uint16_t)(p > 0xFFFFU ? 0xFFFFU : p);

        lit_core_step(&core, dt, &in);

        const lit_outputs_t *o = lit_core_outputs(&core);
        __HAL_TIM_SET_COMPARE(&htim3, TIM_CHANNEL_1,
                              ((uint32_t)o->duty_permille * PWM_PERIOD_TICKS) / 1000U);
        HAL_GPIO_WritePin(PIN_FAN_EN_PORT, PIN_FAN_EN_PIN,
                          o->fan_en ? FAN_EN_ACTIVE_LEVEL
                                    : (FAN_EN_ACTIVE_LEVEL == GPIO_PIN_SET ? GPIO_PIN_RESET : GPIO_PIN_SET));
        HAL_GPIO_WritePin(PIN_LED_PORT, PIN_LED_PIN,
                          o->led_on ? LED_ACTIVE_LEVEL
                                    : (LED_ACTIVE_LEVEL == GPIO_PIN_SET ? GPIO_PIN_RESET : GPIO_PIN_SET));
    }
}
