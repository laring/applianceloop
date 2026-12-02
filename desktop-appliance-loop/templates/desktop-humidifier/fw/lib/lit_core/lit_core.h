#ifndef HUMIDIFIER_CORE_H
#define HUMIDIFIER_CORE_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint32_t since;
    uint8_t wet_samples;
    uint8_t button_samples;
    bool last_button;
    bool press_released;
    bool enabled;
} humidifier_t;

bool humidifier_source_ok(uint8_t advertised, uint8_t attached);
bool humidifier_wet(bool sample_ok, bool calibrated, int32_t delta_ff, int32_t threshold_ff);
bool humidifier_step(humidifier_t *unit, uint32_t now_ms, uint32_t max_run_ms,
                     bool source_ok, bool wet, bool float_closed, bool switch_ok, bool pressed);
void humidifier_stop(humidifier_t *unit);
void humidifier_command(uint8_t frame[8], uint8_t command, uint8_t minutes, uint8_t power);

#endif
