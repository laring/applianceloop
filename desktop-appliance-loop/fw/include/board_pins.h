/* 由 scripts/gen_pins.py 根据 spec/product.yaml 生成，请勿手改 */
#ifndef BOARD_PINS_H
#define BOARD_PINS_H

#include "stm32c0xx_hal.h"

/* PWM_FAN / FAN_PWM: PA6, TSSOP20 脚 13, out, TIM3_CH1 */
#define PIN_FAN_PWM_PORT GPIOA
#define PIN_FAN_PWM_PIN  GPIO_PIN_6
#define PIN_FAN_PWM_AF   1U

/* TACH_FAN / FAN_TACH: PA7, TSSOP20 脚 14, in, TIM14_CH1 */
#define PIN_FAN_TACH_PORT GPIOA
#define PIN_FAN_TACH_PIN  GPIO_PIN_7
#define PIN_FAN_TACH_AF   4U

/* BTN_MODE / BTN: PA8, TSSOP20 脚 15, in */
#define PIN_BTN_PORT GPIOA
#define PIN_BTN_PIN  GPIO_PIN_8

/* LED_STATUS / LED: PA3, TSSOP20 脚 10, out */
#define PIN_LED_PORT GPIOA
#define PIN_LED_PIN  GPIO_PIN_3

/* FAN_EN / FAN_EN: PA5, TSSOP20 脚 12, out */
#define PIN_FAN_EN_PORT GPIOA
#define PIN_FAN_EN_PIN  GPIO_PIN_5

/* FAULT_N / FAULT_N: PA4, TSSOP20 脚 11, in */
#define PIN_FAULT_N_PORT GPIOA
#define PIN_FAULT_N_PIN  GPIO_PIN_4

/* 风扇 PWM 与测速参数：由 spec 的 firmware.pwm_freq_hz 与风扇 tach_ppr 换算 */
#define LIT_PWM_FREQ_HZ       25000U
#define LIT_PWM_PSC           0U
#define LIT_PWM_PERIOD_TICKS  1920U
#define LIT_TACH_PPR          2U

#endif /* BOARD_PINS_H */
