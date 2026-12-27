#include "button.h"

void button_init(button_t *b, uint16_t debounce_ms, uint16_t long_ms)
{
    b->level = 0; b->long_fired = 0; b->cnt_ms = 0; b->held_ms = 0;
    b->debounce_ms = debounce_ms; b->long_ms = long_ms;
}

uint8_t button_step(button_t *b, uint32_t dt, uint8_t raw)
{
    uint8_t ev = BTN_EV_NONE;
    raw = raw ? 1 : 0;
    if (raw != b->level) {
        b->cnt_ms = dt >= (uint32_t)(b->debounce_ms - b->cnt_ms) ? b->debounce_ms : (uint16_t)(b->cnt_ms + dt);
        if (b->cnt_ms >= b->debounce_ms) {
            b->level = raw; b->cnt_ms = 0;
            if (raw) { b->held_ms = 0; b->long_fired = 0; ev |= BTN_EV_PRESS; }
            else if (!b->long_fired) ev |= BTN_EV_SHORT;
        }
    } else {
        b->cnt_ms = 0;
    }
    if (b->level && b->long_ms && !b->long_fired) {
        b->held_ms = dt >= (uint32_t)(b->long_ms - b->held_ms) ? b->long_ms : (uint16_t)(b->held_ms + dt);
        if (b->held_ms >= b->long_ms) { b->long_fired = 1; ev |= BTN_EV_LONG; }
    }
    return ev;
}
