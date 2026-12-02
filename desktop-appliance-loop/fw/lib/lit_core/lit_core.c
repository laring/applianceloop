#include "lit_core.h"
#include "lit_config.h"

static void stop_fan(lit_core_t *c, lit_fault_t fault)
{
    const bool faulted = fault != LIT_FAULT_NONE;
    c->out = (lit_outputs_t){
        .led_on = faulted,
        .state = faulted ? LIT_STATE_FAULT : LIT_STATE_OFF,
        .fault = fault,
    };
    c->target_permille = 0;
    c->stall_ms = 0;
    c->oc_ms = 0;
    c->led_mode = faulted ? LED_MODE_FAST : LED_MODE_OFF;
    c->flash_left = 0;
    c->led_t = faulted ? LIT_LED_FAULT_HALF_MS : 0;
}

static void select_speed(lit_core_t *c, lit_state_t state)
{
    const bool low = state == LIT_STATE_LOW;
    c->out.state = state;
    c->out.fan_en = 1;
    c->target_permille = low ? LIT_DUTY_LOW_PERMILLE : LIT_DUTY_HIGH_PERMILLE;
    c->out.led_on = 0;
    c->led_mode = LED_MODE_FLASH;
    c->flash_left = low ? 1 : 2;
    c->led_t = LIT_LED_FLASH_OFF_MS;
}

static bool timer_expired(uint32_t *elapsed, uint32_t dt_ms, uint32_t limit)
{
    if (dt_ms >= limit - *elapsed) {
        return true;
    }
    *elapsed += dt_ms;
    return false;
}

static lit_fault_t running_fault(lit_core_t *c, uint32_t dt_ms, const lit_inputs_t *in)
{
    if (in->fault_n) {
        c->oc_ms = 0;
    } else if (timer_expired(&c->oc_ms, dt_ms, LIT_OC_DEBOUNCE_MS)) {
        return LIT_FAULT_OVERCURRENT;
    }

    if (in->tach_pulses) {
        c->stall_ms = 0;
    } else if (timer_expired(&c->stall_ms, dt_ms, LIT_STALL_TIMEOUT_MS)) {
        return LIT_FAULT_STALL;
    }
    return LIT_FAULT_NONE;
}

static void update_led(lit_core_t *c, uint32_t dt_ms)
{
    if (c->led_mode == LED_MODE_FAST && dt_ms >= (uint32_t)c->led_t) {
        dt_ms -= (uint32_t)c->led_t;
        if ((dt_ms / LIT_LED_FAULT_HALF_MS) % 2U == 0U) {
            c->out.led_on = !c->out.led_on;
        }
        c->led_t = (int32_t)(LIT_LED_FAULT_HALF_MS - dt_ms % LIT_LED_FAULT_HALF_MS);
        return;
    }

    while (c->led_mode == LED_MODE_FLASH && dt_ms >= (uint32_t)c->led_t) {
        dt_ms -= (uint32_t)c->led_t;
        c->out.led_on = !c->out.led_on;
        if (c->out.led_on) {
            c->flash_left--;
            if (c->flash_left == 0) {
                c->led_mode = LED_MODE_STEADY;
                return;
            }
        }
        c->led_t = c->out.led_on ? LIT_LED_FLASH_ON_MS : LIT_LED_FLASH_OFF_MS;
    }

    if (c->led_mode == LED_MODE_FLASH || c->led_mode == LED_MODE_FAST) {
        c->led_t -= (int32_t)dt_ms;
    }
}

void lit_core_init(lit_core_t *c)
{
    *c = (lit_core_t){0};
}

void lit_core_step(lit_core_t *c, uint32_t dt_ms, const lit_inputs_t *in)
{
    const bool pressed = button_step(&c->btn, dt_ms, in->button_raw != 0,
                                     LIT_BTN_DEBOUNCE_MS);
    if (c->out.state == LIT_STATE_FAULT) {
        if (pressed && in->fault_n) {
            stop_fan(c, LIT_FAULT_NONE);
        } else {
            update_led(c, dt_ms);
        }
        return;
    }

    /* Check the running fan before allowing a simultaneous press to change modes. */
    if (c->out.fan_en) {
        const lit_fault_t fault = running_fault(c, dt_ms, in);
        if (fault != LIT_FAULT_NONE) {
            stop_fan(c, fault);
            return;
        }
    }

    if (pressed) {
        if (c->out.state == LIT_STATE_HIGH) {
            stop_fan(c, LIT_FAULT_NONE);
        } else {
            select_speed(c, c->out.state == LIT_STATE_OFF ? LIT_STATE_LOW : LIT_STATE_HIGH);
        }
        return;
    }

    if (c->out.fan_en) {
        const uint32_t slope = LIT_RAMP_PERMILLE_PER_MS;
        const uint32_t remaining = c->target_permille - c->out.duty_permille;
        if (dt_ms >= (remaining + slope - 1U) / slope) {
            c->out.duty_permille = c->target_permille;
        } else {
            c->out.duty_permille += (uint16_t)(dt_ms * slope);
        }
        update_led(c, dt_ms);
    }
}
