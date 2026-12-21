#include "lit_core.h"
#include "lit_config.h"

static uint32_t elapsed(uint32_t value, uint32_t delta, uint32_t limit)
{
    return delta >= limit - value ? limit : value + delta;
}

static void enter(lit_core_t *core, lit_state_t state, lit_fault_t fault)
{
    const uint8_t was_running = core->outputs.fan_en;
    core->outputs.state = state;
    core->outputs.fault = fault;
    core->outputs.fan_en = state == LIT_STATE_LOW || state == LIT_STATE_HIGH;
    if (!core->outputs.fan_en) core->outputs.duty_permille = 0;
    if (!was_running || !core->outputs.fan_en) {
        core->tach_silence_ms = 0;
        core->fault_low_ms = 0;
    }
    core->led_ms = 0;
}

static uint8_t pressed(lit_core_t *core, uint32_t dt, uint8_t input)
{
    if (input != core->button_candidate) {
        core->button_candidate = input;
        core->button_ms = 0;
    }
    core->button_ms = elapsed(core->button_ms, dt, LIT_BTN_DEBOUNCE_MS);
    if (core->button_ms < LIT_BTN_DEBOUNCE_MS || input == core->button_stable) return 0;
    core->button_stable = input;
    return input;
}

static void update_led(lit_core_t *core, uint32_t dt)
{
    lit_outputs_t *outputs = &core->outputs;
    if (outputs->state == LIT_STATE_FAULT) {
        const uint32_t period = 2U * LIT_LED_FAULT_HALF_MS;
        core->led_ms = (core->led_ms + dt % period) % period;
        outputs->led_on = core->led_ms < LIT_LED_FAULT_HALF_MS;
    } else if (outputs->fan_en) {
        const uint32_t period = LIT_LED_FLASH_ON_MS + LIT_LED_FLASH_OFF_MS;
        const uint32_t limit = period * (outputs->state == LIT_STATE_HIGH ? 2U : 1U);
        core->led_ms = elapsed(core->led_ms, dt, limit);
        outputs->led_on = core->led_ms == limit || core->led_ms % period < LIT_LED_FLASH_ON_MS;
    } else {
        outputs->led_on = 0;
    }
}

void lit_core_init(lit_core_t *core)
{
    *core = (lit_core_t){0};
}

void lit_core_step(lit_core_t *core, uint32_t dt, const lit_inputs_t *inputs)
{
    lit_outputs_t *outputs = &core->outputs;
    const uint8_t was_running = outputs->fan_en;
    lit_state_t previous = outputs->state;

    if (pressed(core, dt, inputs->button_raw != 0)) {
        switch (outputs->state) {
        case LIT_STATE_OFF:
            if (inputs->fault_n) enter(core, LIT_STATE_LOW, LIT_FAULT_NONE);
            else enter(core, LIT_STATE_FAULT, LIT_FAULT_OVERCURRENT);
            break;
        case LIT_STATE_LOW:
            enter(core, LIT_STATE_HIGH, LIT_FAULT_NONE);
            break;
        case LIT_STATE_HIGH:
            enter(core, LIT_STATE_OFF, LIT_FAULT_NONE);
            break;
        case LIT_STATE_FAULT:
            if (inputs->fault_n) enter(core, LIT_STATE_OFF, LIT_FAULT_NONE);
            break;
        }
    }
    if (outputs->fan_en) {
        const uint32_t step = was_running ? dt : 0;
        core->fault_low_ms = inputs->fault_n ? 0 : elapsed(core->fault_low_ms, step, LIT_OC_DEBOUNCE_MS);
        core->tach_silence_ms = inputs->tach_pulses ? 0 : elapsed(core->tach_silence_ms, step, LIT_STALL_TIMEOUT_MS);
        if (core->fault_low_ms == LIT_OC_DEBOUNCE_MS) enter(core, LIT_STATE_FAULT, LIT_FAULT_OVERCURRENT);
        else if (core->tach_silence_ms == LIT_STALL_TIMEOUT_MS) enter(core, LIT_STATE_FAULT, LIT_FAULT_STALL);
        else {
            const uint16_t target = outputs->state == LIT_STATE_LOW ? LIT_DUTY_LOW_PERMILLE : LIT_DUTY_HIGH_PERMILLE;
            const uint32_t remaining = target - outputs->duty_permille;
            const uint64_t increment = (uint64_t)step * LIT_RAMP_PERMILLE_PER_MS;
            outputs->duty_permille += (uint16_t)(increment < remaining ? increment : remaining);
        }
    }
    update_led(core, previous == outputs->state ? dt : 0);
}

const lit_outputs_t *lit_core_outputs(const lit_core_t *core)
{
    return &core->outputs;
}
