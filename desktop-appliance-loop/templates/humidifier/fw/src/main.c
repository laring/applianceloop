/* 加湿器固件 · 硬件层（STM32C011F6，ST HAL）
 * 水位检测：DRIVE_A/DRIVE_B 交替输出短脉冲（正向读 SENSE_B，反向读 SENSE_A，净直流为零），其余时间两路都为低。
 * 业务逻辑全部在 lib/lit_core。安全原则：任何采样失败都不报有效读数，由核心的采样超时保护停雾化。
 * 未经实物验证：ADC 采样时间、脉冲建立时间、阈值与实际水电阻均待实物确认。 */
#include "stm32c0xx_hal.h"
#include "board_pins.h"
#include "lit_core.h"

static ADC_HandleTypeDef hadc;
static IWDG_HandleTypeDef hiwdg;
static humi_t humi;
static const uint32_t ADC_CH[] = {ADC_CHANNEL_0, ADC_CHANNEL_1, ADC_CHANNEL_2, ADC_CHANNEL_3, ADC_CHANNEL_4,
                                  ADC_CHANNEL_5, ADC_CHANNEL_6, ADC_CHANNEL_7, ADC_CHANNEL_8};

static void outputs_safe(void)                         /* 雾化关、检测脚低、指示灯灭 */
{
    HAL_GPIO_WritePin(PIN_MIST_EN_PORT, PIN_MIST_EN_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(PIN_DRIVE_A_PORT, PIN_DRIVE_A_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(PIN_DRIVE_B_PORT, PIN_DRIVE_B_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(PIN_LED_RUN_PORT, PIN_LED_RUN_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(PIN_LED_WARN_PORT, PIN_LED_WARN_PIN, GPIO_PIN_RESET);
}

void Error_Handler(void)
{
    __disable_irq();
    outputs_safe();
    while (1) { }                                      /* 看门狗将复位；MIST_EN 有外部下拉保证默认关断 */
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
    outputs_safe();                                    /* 先置安全态再配置为输出 */
    GPIO_InitTypeDef g = {0};
    g.Mode = GPIO_MODE_OUTPUT_PP; g.Pull = GPIO_NOPULL; g.Speed = GPIO_SPEED_FREQ_LOW;
    g.Pin = PIN_MIST_EN_PIN;  HAL_GPIO_Init(PIN_MIST_EN_PORT, &g);
    g.Pin = PIN_DRIVE_A_PIN;  HAL_GPIO_Init(PIN_DRIVE_A_PORT, &g);
    g.Pin = PIN_DRIVE_B_PIN;  HAL_GPIO_Init(PIN_DRIVE_B_PORT, &g);
    g.Pin = PIN_LED_RUN_PIN;  HAL_GPIO_Init(PIN_LED_RUN_PORT, &g);
    g.Pin = PIN_LED_WARN_PIN; HAL_GPIO_Init(PIN_LED_WARN_PORT, &g);
    g.Mode = GPIO_MODE_ANALOG; g.Pull = GPIO_NOPULL;   /* 水位检测的两个节点 */
    g.Pin = PIN_SENSE_A_PIN;  HAL_GPIO_Init(PIN_SENSE_A_PORT, &g);
    g.Pin = PIN_SENSE_B_PIN;  HAL_GPIO_Init(PIN_SENSE_B_PORT, &g);
    g.Mode = GPIO_MODE_INPUT; g.Pull = GPIO_PULLUP;    /* 按键：按下接地 */
    g.Pin = PIN_BTN_PIN;      HAL_GPIO_Init(PIN_BTN_PORT, &g);
    g.Pull = GPIO_NOPULL;                              /* FAULT_N：板上外部上拉 */
    g.Pin = PIN_FAULT_N_PIN;  HAL_GPIO_Init(PIN_FAULT_N_PORT, &g);
}

static void adc_init(void)
{
    __HAL_RCC_ADC_CLK_ENABLE();
    hadc.Instance = ADC1;
    hadc.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
    hadc.Init.Resolution = ADC_RESOLUTION_12B;
    hadc.Init.DataAlign = ADC_DATAALIGN_RIGHT;
    hadc.Init.ScanConvMode = ADC_SCAN_DISABLE;         /* 可配置序列：每次只转换 rank 1 的通道 */
    hadc.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    hadc.Init.LowPowerAutoWait = DISABLE;
    hadc.Init.LowPowerAutoPowerOff = DISABLE;
    hadc.Init.ContinuousConvMode = DISABLE;
    hadc.Init.NbrOfConversion = 1;
    hadc.Init.DiscontinuousConvMode = DISABLE;
    hadc.Init.ExternalTrigConv = ADC_SOFTWARE_START;
    hadc.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
    hadc.Init.DMAContinuousRequests = DISABLE;
    hadc.Init.Overrun = ADC_OVR_DATA_OVERWRITTEN;
    hadc.Init.SamplingTimeCommon1 = ADC_SAMPLETIME_39CYCLES_5;   /* 源阻抗约 4.7 kΩ，采样时间取长一些——待实测 */
    hadc.Init.SamplingTimeCommon2 = ADC_SAMPLETIME_39CYCLES_5;
    hadc.Init.OversamplingMode = DISABLE;
    hadc.Init.TriggerFrequencyMode = ADC_TRIGGER_FREQ_HIGH;
    if (HAL_ADC_Init(&hadc) != HAL_OK) Error_Handler();
    if (HAL_ADCEx_Calibration_Start(&hadc) != HAL_OK) Error_Handler();
}

static int adc_read(uint32_t ch_index, uint16_t *out)   /* 返回 1 = 成功 */
{
    ADC_ChannelConfTypeDef c = {0};
    c.Channel = ADC_CH[ch_index];
    c.Rank = ADC_REGULAR_RANK_1;
    c.SamplingTime = ADC_SAMPLINGTIME_COMMON_1;
    if (HAL_ADC_ConfigChannel(&hadc, &c) != HAL_OK) return 0;
    if (HAL_ADC_Start(&hadc) != HAL_OK) return 0;
    int ok = (HAL_ADC_PollForConversion(&hadc, 5) == HAL_OK);
    if (ok) *out = (uint16_t)HAL_ADC_GetValue(&hadc);
    HAL_ADC_Stop(&hadc);
    return ok;
}

/* 一次完整检测：正向脉冲读节点 B，反向脉冲读节点 A；两路都为低时才结束，保证净直流为零 */
static int sense(uint16_t *pos, uint16_t *neg)
{
    int ok = 1;
    HAL_GPIO_WritePin(PIN_DRIVE_A_PORT, PIN_DRIVE_A_PIN, GPIO_PIN_SET);
    HAL_Delay(HUMI_PULSE_MS);
    ok &= adc_read(PIN_SENSE_B_ADC_CH, pos);
    HAL_GPIO_WritePin(PIN_DRIVE_A_PORT, PIN_DRIVE_A_PIN, GPIO_PIN_RESET);
    HAL_Delay(1);                                      /* 放电 */
    HAL_GPIO_WritePin(PIN_DRIVE_B_PORT, PIN_DRIVE_B_PIN, GPIO_PIN_SET);
    HAL_Delay(HUMI_PULSE_MS);
    ok &= adc_read(PIN_SENSE_A_ADC_CH, neg);
    HAL_GPIO_WritePin(PIN_DRIVE_B_PORT, PIN_DRIVE_B_PIN, GPIO_PIN_RESET);
    return ok;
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
    adc_init();
    humi_init(&humi);
    iwdg_init();
    uint32_t last = HAL_GetTick(), since_sense = 0;
    for (;;) {
        uint32_t now = HAL_GetTick(), dt = now - last;
        if (dt == 0U) continue;
        last = now;
        HAL_IWDG_Refresh(&hiwdg);                       /* 仅在系统节拍前进时喂狗 */

        humi_inputs_t in = {0};
        in.button_raw = (HAL_GPIO_ReadPin(PIN_BTN_PORT, PIN_BTN_PIN) == GPIO_PIN_RESET);
        in.fault_n = (HAL_GPIO_ReadPin(PIN_FAULT_N_PORT, PIN_FAULT_N_PIN) == GPIO_PIN_SET);
        if (!humi.out.sensing) since_sense = HUMI_SENSE_PERIOD_MS;      /* 开始检测时立即采第一个样 */
        else since_sense += dt;
        if (humi.out.sensing && since_sense >= HUMI_SENSE_PERIOD_MS) {
            since_sense = 0;
            in.sample_valid = (uint8_t)sense(&in.adc_pos, &in.adc_neg); /* 失败则不报有效读数，由核心的超时保护兜底 */
        }
        humi_step(&humi, dt, &in);

        HAL_GPIO_WritePin(PIN_MIST_EN_PORT, PIN_MIST_EN_PIN, humi.out.mist_en ? GPIO_PIN_SET : GPIO_PIN_RESET);   /* 使能高有效（已核对） */
        HAL_GPIO_WritePin(PIN_LED_RUN_PORT, PIN_LED_RUN_PIN, humi.out.led_run ? GPIO_PIN_SET : GPIO_PIN_RESET);   /* LED 高点亮：假设 */
        HAL_GPIO_WritePin(PIN_LED_WARN_PORT, PIN_LED_WARN_PIN, humi.out.led_warn ? GPIO_PIN_SET : GPIO_PIN_RESET);
    }
}
