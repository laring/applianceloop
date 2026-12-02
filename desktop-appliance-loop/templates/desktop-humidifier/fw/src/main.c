#include "stm32c0xx_hal.h"
#include "board_pins.h"
#include "humidifier_config.h"
#include "lit_core.h"
#include <string.h>

#define FDC_ADDR (0x50U << 1)
#define USB_CC_ADDR (0x47U << 1)
#define FDC_CONFIG 0x0CU
#define I2C_TIMEOUT 6U

static I2C_HandleTypeDef i2c;
static UART_HandleTypeDef uart;
static IWDG_HandleTypeDef watchdog;

static void arm_output(bool on)
{
    HAL_GPIO_WritePin(PIN_ARM_PORT, PIN_ARM_PIN, on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

static void pin_init(GPIO_TypeDef *port, uint16_t pin, uint32_t mode, uint32_t pull, uint32_t alternate)
{
    GPIO_InitTypeDef config = {.Pin = pin, .Mode = mode, .Pull = pull,
                               .Speed = GPIO_SPEED_FREQ_LOW, .Alternate = alternate};
    HAL_GPIO_Init(port, &config);
}

static bool hardware_init(void)
{
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    arm_output(false);
    pin_init(PIN_ARM_PORT, PIN_ARM_PIN, GPIO_MODE_OUTPUT_PP, GPIO_NOPULL, 0);
    pin_init(PIN_STATUS_LED_PORT, PIN_STATUS_LED_PIN, GPIO_MODE_OUTPUT_PP, GPIO_NOPULL, 0);
    pin_init(PIN_BTN_PORT, PIN_BTN_PIN, GPIO_MODE_INPUT, GPIO_PULLUP, 0);
    pin_init(PIN_FLOAT_OK_PORT, PIN_FLOAT_OK_PIN, GPIO_MODE_INPUT, GPIO_NOPULL, 0);
    pin_init(PIN_FAULT_N_PORT, PIN_FAULT_N_PIN, GPIO_MODE_INPUT, GPIO_NOPULL, 0);

    RCC_OscInitTypeDef osc = {.OscillatorType = RCC_OSCILLATORTYPE_HSI,
                             .HSIState = RCC_HSI_ON, .HSIDiv = RCC_HSI_DIV1,
                             .HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT};
    if (HAL_RCC_OscConfig(&osc) != HAL_OK) return false;
    RCC_ClkInitTypeDef clk = {.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_PCLK1,
                             .SYSCLKSource = RCC_SYSCLKSOURCE_HSI, .AHBCLKDivider = RCC_SYSCLK_DIV1,
                             .APB1CLKDivider = RCC_HCLK_DIV1};
    if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_1) != HAL_OK) return false;

    __HAL_RCC_I2C1_CLK_ENABLE();
    pin_init(PIN_SCL_PORT, PIN_SCL_PIN, GPIO_MODE_AF_OD, GPIO_NOPULL, PIN_SCL_AF);
    pin_init(PIN_SDA_PORT, PIN_SDA_PIN, GPIO_MODE_AF_OD, GPIO_NOPULL, PIN_SDA_AF);
    i2c.Instance = I2C1;
    /* 48 MHz PCLK1: nominal 80 kHz, external 4.7 kΩ pullups. Verify on the assembled bus. */
    i2c.Init.Timing = 0x3093444AU;
    i2c.Init.AddressingMode = I2C_ADDRESSINGMODE_7BIT;
    if (HAL_I2C_Init(&i2c) != HAL_OK) return false;

    __HAL_RCC_USART2_CLK_ENABLE();
    pin_init(PIN_ATOM_TX_PORT, PIN_ATOM_TX_PIN, GPIO_MODE_AF_PP, GPIO_NOPULL, PIN_ATOM_TX_AF);
    pin_init(PIN_ATOM_RX_PORT, PIN_ATOM_RX_PIN, GPIO_MODE_AF_PP, GPIO_PULLUP, PIN_ATOM_RX_AF);
    uart.Instance = USART2;
    uart.Init = (UART_InitTypeDef){.BaudRate = 9600, .WordLength = UART_WORDLENGTH_8B,
        .StopBits = UART_STOPBITS_1, .Parity = UART_PARITY_NONE, .Mode = UART_MODE_TX_RX,
        .HwFlowCtl = UART_HWCONTROL_NONE, .OverSampling = UART_OVERSAMPLING_16,
        .OneBitSampling = UART_ONE_BIT_SAMPLE_DISABLE, .ClockPrescaler = UART_PRESCALER_DIV1};
    if (HAL_UART_Init(&uart) != HAL_OK) return false;
    watchdog.Instance = IWDG;
    watchdog.Init = (IWDG_InitTypeDef){.Prescaler = IWDG_PRESCALER_32,
                                    .Reload = 499, .Window = IWDG_WINDOW_DISABLE};
    return HAL_IWDG_Init(&watchdog) == HAL_OK;
}

static bool fdc_read(uint8_t reg, uint16_t *value)
{
    uint8_t data[2];
    if (HAL_I2C_Mem_Read(&i2c, FDC_ADDR, reg, I2C_MEMADD_SIZE_8BIT,
                         data, sizeof data, I2C_TIMEOUT) != HAL_OK) return false;
    *value = (uint16_t)((uint16_t)data[0] << 8) | data[1];
    return true;
}

static bool fdc_write(uint8_t reg, uint16_t value)
{
    uint8_t data[2] = {(uint8_t)(value >> 8), (uint8_t)value};
    return HAL_I2C_Mem_Write(&i2c, FDC_ADDR, reg, I2C_MEMADD_SIZE_8BIT,
                            data, sizeof data, I2C_TIMEOUT) == HAL_OK;
}

static bool fdc_start(void)
{
    uint16_t device;
    return fdc_read(0xFFU, &device) && device == 0x1004U
        && fdc_write(0x08U, (uint16_t)(0x1000U | (HUM_CAPDAC_LEVEL << 5)))
        && fdc_write(0x09U, (uint16_t)(0x3000U | (HUM_CAPDAC_REF << 5)))
        && fdc_write(FDC_CONFIG, 0x05C0U);  /* 100 S/s, two repeated conversions */
}

static bool fdc_channel(uint8_t reg, unsigned capdac, int32_t *ff)
{
    uint16_t high, low;
    if (!fdc_read(reg, &high) || !fdc_read(reg + 1U, &low)) return false;
    const int32_t raw = (int32_t)(int16_t)high * 256 + (low >> 8);
    /* Reject near-rail readings. At ±15 pF the converter is approaching saturation. */
    if (raw <= -7864320L || raw >= 7864320L) return false;
    *ff = (raw * 125 / 65536) + (int32_t)capdac * 3125;
    return *ff >= 0;
}

static bool read_level(int32_t *delta)
{
    uint16_t done;
    int32_t level, reference;
    if (!fdc_read(FDC_CONFIG, &done) || (done & 0x000CU) != 0x000CU
            || !fdc_channel(0x00U, HUM_CAPDAC_LEVEL, &level)
            || !fdc_channel(0x02U, HUM_CAPDAC_REF, &reference)) return false;
    *delta = level - reference;
    return true;
}

static bool source_ok(void)
{
    uint8_t current, attach;
    return HAL_I2C_Mem_Read(&i2c, USB_CC_ADDR, 0x08U, I2C_MEMADD_SIZE_8BIT,
                           &current, 1, I2C_TIMEOUT) == HAL_OK
        && HAL_I2C_Mem_Read(&i2c, USB_CC_ADDR, 0x09U, I2C_MEMADD_SIZE_8BIT,
                            &attach, 1, I2C_TIMEOUT) == HAL_OK
        && humidifier_source_ok(current, attach);
}

static bool send_command(uint8_t command, uint8_t minutes, uint8_t power)
{
    uint8_t tx[8], rx[8];
    humidifier_command(tx, command, minutes, power);
    __HAL_UART_SEND_REQ(&uart, UART_RXDATA_FLUSH_REQUEST);
    if (HAL_UART_Transmit(&uart, tx, sizeof tx, 15) != HAL_OK) return false;
    return HAL_UART_Receive(&uart, rx, sizeof rx, 30) == HAL_OK && memcmp(tx, rx, sizeof tx) == 0;
}

int main(void)
{
    HAL_Init();
    if (!hardware_init()) {
        arm_output(false);
        for (;;) { }
    }
    humidifier_t state = {0};
    bool sensor_ready = fdc_start();
    bool previous_on = false, acknowledged = false;
    uint32_t enabled_at = 0, last_command = 0;
    for (;;) {
        uint32_t now = HAL_GetTick();
        int32_t delta = 0;
        const bool sampled = sensor_ready && read_level(&delta);
        const bool wet = humidifier_wet(sampled, HUM_LEVEL_CALIBRATED, delta, HUM_WET_THRESHOLD_FF);
        const bool usb_ready = source_ok();
        const bool float_closed = HAL_GPIO_ReadPin(PIN_FLOAT_OK_PORT, PIN_FLOAT_OK_PIN) == GPIO_PIN_SET;
        const bool switch_ok = HAL_GPIO_ReadPin(PIN_FAULT_N_PORT, PIN_FAULT_N_PIN) == GPIO_PIN_SET;
        const bool pressed = HAL_GPIO_ReadPin(PIN_BTN_PORT, PIN_BTN_PIN) == GPIO_PIN_RESET;
        bool on = humidifier_step(&state, now, HUM_MAX_RUN_MS, usb_ready, wet, float_closed, switch_ok, pressed);
        if (!on) {
            arm_output(false);
            acknowledged = false;
        } else if (!previous_on) {
            enabled_at = now;
            arm_output(true);
        } else if (!acknowledged && now - enabled_at >= 100U) {
            const bool mode_ok = send_command(2, 0, 0);
            HAL_Delay(10);
            acknowledged = mode_ok && source_ok()
                && HAL_GPIO_ReadPin(PIN_FLOAT_OK_PORT, PIN_FLOAT_OK_PIN) == GPIO_PIN_SET
                && HAL_GPIO_ReadPin(PIN_FAULT_N_PORT, PIN_FAULT_N_PIN) == GPIO_PIN_SET
                && send_command(1, 1, 3);
            if (!acknowledged) humidifier_stop(&state);
            last_command = HAL_GetTick();
        } else if (acknowledged && now - last_command >= 30000U) {
            /* 1 minute module timer gives an independent stop if communication is lost. */
            if (!send_command(1, 1, 3)) humidifier_stop(&state);
            last_command = HAL_GetTick();
        }
        if (!state.enabled) arm_output(false);
        previous_on = state.enabled;
        HAL_GPIO_WritePin(PIN_STATUS_LED_PORT, PIN_STATUS_LED_PIN,
                          acknowledged && state.enabled ? GPIO_PIN_SET : GPIO_PIN_RESET);
        if (!sensor_ready) sensor_ready = fdc_start();
        HAL_IWDG_Refresh(&watchdog);
        HAL_Delay(30);
    }
}
