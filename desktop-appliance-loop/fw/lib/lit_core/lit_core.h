#ifndef LIT_CORE_H
#define LIT_CORE_H

#include <stdint.h>

typedef enum { LIT_STATE_OFF, LIT_STATE_LOW, LIT_STATE_HIGH, LIT_STATE_FAULT } lit_state_t;
typedef enum { LIT_FAULT_NONE, LIT_FAULT_STALL, LIT_FAULT_OVERCURRENT } lit_fault_t;

typedef struct {
    uint8_t button_raw;
    uint8_t fault_n;
    uint16_t tach_pulses;
} lit_inputs_t;

typedef struct {
    lit_state_t state;
    lit_fault_t fault;
    uint8_t fan_en;
    uint8_t led_on;
    uint16_t duty_permille;
} lit_outputs_t;

typedef struct {
    lit_outputs_t outputs;
    uint32_t button_ms;
    uint32_t tach_silence_ms;
    uint32_t fault_low_ms;
    uint32_t led_ms;
    uint8_t button_candidate;
    uint8_t button_stable;
} lit_core_t;

void lit_core_init(lit_core_t *core);
void lit_core_step(lit_core_t *core, uint32_t dt_ms, const lit_inputs_t *inputs);
const lit_outputs_t *lit_core_outputs(const lit_core_t *core);

#endif
