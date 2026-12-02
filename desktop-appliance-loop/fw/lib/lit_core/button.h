#ifndef LIT_BUTTON_H
#define LIT_BUTTON_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint32_t transition_ms;
    bool pressed;
} button_t;

/* Report a new press once, after the input has stayed on its new level. */
static inline bool button_step(button_t *button, uint32_t dt_ms, bool raw_pressed,
                               uint32_t debounce_ms)
{
    if (raw_pressed == button->pressed) {
        button->transition_ms = 0;
        return false;
    }

    if (button->transition_ms < debounce_ms &&
        dt_ms < debounce_ms - button->transition_ms) {
        button->transition_ms += dt_ms;
        return false;
    }

    button->pressed = raw_pressed;
    button->transition_ms = 0;
    return button->pressed;
}

#endif
