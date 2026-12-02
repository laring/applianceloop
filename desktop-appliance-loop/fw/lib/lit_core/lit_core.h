#ifndef LIT_CORE_H
#define LIT_CORE_H
/* 可移植的风扇控制核心：不含任何硬件访问，可在主机上做单元测试。 */
#include <stdint.h>
#include "button.h"

typedef enum {
    LIT_STATE_OFF = 0,
    LIT_STATE_LOW,
    LIT_STATE_HIGH,
    LIT_STATE_FAULT
} lit_state_t;

typedef enum {
    LIT_FAULT_NONE = 0,
    LIT_FAULT_STALL,        /* 堵转：长时间无测速脉冲 */
    LIT_FAULT_OVERCURRENT   /* 过流：限流开关故障标志持续有效 */
} lit_fault_t;

typedef struct {
    uint8_t  button_raw;    /* 1 = 按键按下（未去抖） */
    uint8_t  fault_n;       /* 1 = 无故障；0 = 限流开关报故障（FAULT_N 低有效） */
    uint16_t tach_pulses;   /* 自上次调用以来的测速脉冲数 */
} lit_inputs_t;

typedef struct {
    uint16_t    duty_permille;  /* 0..1000 */
    uint8_t     fan_en;         /* 1 = 允许风扇供电 */
    uint8_t     led_on;
    lit_state_t state;
    lit_fault_t fault;
} lit_outputs_t;

typedef enum { LED_MODE_OFF = 0, LED_MODE_FLASH, LED_MODE_STEADY, LED_MODE_FAST } lit_led_mode_t;

typedef struct {
    lit_outputs_t out;
    /* 内部状态，使用者不要直接修改 */
    uint16_t target_permille;
    button_t btn;           /* 共享按键模块（去抖） */
    uint32_t stall_ms;
    uint32_t oc_ms;
    lit_led_mode_t led_mode;
    uint8_t  flash_left;
    int32_t  led_t;
} lit_core_t;

void lit_core_init(lit_core_t *c);
void lit_core_step(lit_core_t *c, uint32_t dt_ms, const lit_inputs_t *in);
static inline const lit_outputs_t *lit_core_outputs(const lit_core_t *c) { return &c->out; }

#endif
