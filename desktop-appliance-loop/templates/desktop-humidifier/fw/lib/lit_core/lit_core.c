#include "lit_core.h"

bool humidifier_source_ok(uint8_t advertised, uint8_t attached)
{
    const unsigned current = (advertised >> 4) & 3U;
    return (attached >> 6) == 2U && (advertised & 0x0EU) == 0U
          && (current == 1U || current == 3U);
}

bool humidifier_wet(bool sample_ok, bool calibrated, int32_t delta_ff, int32_t threshold_ff)
{
    return sample_ok && calibrated && delta_ff >= threshold_ff;
}

void humidifier_stop(humidifier_t *unit)
{
    unit->enabled = false;
    unit->wet_samples = 0;
    unit->press_released = false;
}

bool humidifier_step(humidifier_t *unit, uint32_t now_ms, uint32_t max_run_ms,
                     bool source_ok, bool wet, bool float_closed, bool switch_ok, bool pressed)
{
    /* 插拔、掉电、传感器异常或干态立即停机，重新启动需有新的按键边沿。 */
    if (!source_ok || !wet || !float_closed || !switch_ok ||
        (unit->enabled && now_ms - unit->since >= max_run_ms)) {
        humidifier_stop(unit);
        return false;
    }
    if (unit->wet_samples < 3U) ++unit->wet_samples;
    if (pressed != unit->last_button) {
        unit->last_button = pressed;
        unit->button_samples = 0;
    }
    if (unit->button_samples < 2U) ++unit->button_samples;
    if (unit->button_samples < 2U) return unit->enabled;
    if (!pressed) {
        unit->press_released = true;
    } else if (unit->press_released) {
        unit->press_released = false;
        if (unit->enabled || unit->wet_samples < 3U) {
            humidifier_stop(unit);
        } else {
            unit->enabled = true;
            unit->since = now_ms;
        }
    }
    return unit->enabled;
}

void humidifier_command(uint8_t frame[8], uint8_t command, uint8_t minutes, uint8_t power)
{
    frame[0] = 0x55U;
    frame[1] = 0x31U;
    frame[2] = 0x01U;
    frame[3] = 0x03U;
    frame[4] = command;
    frame[5] = minutes;
    frame[6] = power;
    frame[7] = 0;
    for (unsigned i = 0; i < 7U; ++i) frame[7] += frame[i];
}
