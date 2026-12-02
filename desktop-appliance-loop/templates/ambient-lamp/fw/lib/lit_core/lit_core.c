#include "lit_core.h"

#define DEBOUNCE_MS 20U
static const uint16_t LEVELS[3] = {LAMP_LEVEL0_PERMILLE, LAMP_LEVEL1_PERMILLE, LAMP_LEVEL2_PERMILLE};

void lamp_init(lamp_t *l)
{
    l->mode = LAMP_OFF; l->level = 1; l->scale_permille = 1000; l->est_ma = 0;
    l->btn_level = 0; l->btn_ms = 0; l->press_ms = 0; l->long_done = 0; l->t_ms = 0;
    for (size_t i = 0; i < LAMP_LED_COUNT; i++) l->px[i] = (rgb_t){0, 0, 0};
}

void lamp_step(lamp_t *l, uint32_t dt, uint8_t raw)
{
    l->t_ms += dt;
    raw = raw ? 1 : 0;
    if (raw != l->btn_level) {                        /* 去抖 */
        l->btn_ms = (uint16_t)(l->btn_ms + dt);
        if (l->btn_ms >= DEBOUNCE_MS) {
            l->btn_level = raw; l->btn_ms = 0;
            if (raw) { l->press_ms = 0; l->long_done = 0; }
            else if (!l->long_done) l->mode = (lamp_mode_t)((l->mode + 1) % LAMP_MODE_COUNT);   /* 短按：切换模式 */
        }
    } else {
        l->btn_ms = 0;
    }
    if (l->btn_level && !l->long_done) {              /* 长按：切换亮度档，每次按住只触发一次 */
        l->press_ms = (uint16_t)(l->press_ms + dt);
        if (l->press_ms >= LAMP_LONG_PRESS_MS) { l->level = (uint8_t)((l->level + 1) % 3); l->long_done = 1; }
    }
}

static rgb_t scale(rgb_t c, uint32_t pm)
{
    return (rgb_t){(uint8_t)((c.r * pm + 500) / 1000), (uint8_t)((c.g * pm + 500) / 1000), (uint8_t)((c.b * pm + 500) / 1000)};
}

static rgb_t hue(uint32_t h)                          /* h: 0..1535，六段 */
{
    uint8_t f = (uint8_t)(h % 256), q = (uint8_t)(255 - f);
    switch ((h / 256) % 6) {
    case 0:  return (rgb_t){255, f, 0};
    case 1:  return (rgb_t){q, 255, 0};
    case 2:  return (rgb_t){0, 255, f};
    case 3:  return (rgb_t){0, q, 255};
    case 4:  return (rgb_t){f, 0, 255};
    default: return (rgb_t){255, 0, q};
    }
}

void lamp_render(lamp_t *l)
{
    const rgb_t warm = {255, 147, 41}, cool = {201, 226, 255};
    uint32_t pm = LEVELS[l->level];
    for (size_t i = 0; i < LAMP_LED_COUNT; i++) {
        rgb_t c = {0, 0, 0};
        switch (l->mode) {
        case LAMP_WARM: c = warm; break;
        case LAMP_COOL: c = cool; break;
        case LAMP_BREATHE: {                          /* 4 s 三角波，亮度 20%..100% */
            uint32_t ph = l->t_ms % 4000U, up = ph < 2000U ? ph : 4000U - ph;
            c = scale(warm, 200U + 800U * up / 2000U);
            break; }
        case LAMP_RAINBOW: c = hue(l->t_ms / 20U + (uint32_t)i * 1536U / LAMP_LED_COUNT); break;
        default: break;
        }
        l->px[i] = scale(c, pm);
    }
    /* 电流限幅：估算 = 各通道占比 × 每通道最大电流 + 静态电流；超预算则整体等比缩小 */
    uint32_t sum = 0;
    for (size_t i = 0; i < LAMP_LED_COUNT; i++) sum += (uint32_t)l->px[i].r + l->px[i].g + l->px[i].b;
    uint32_t led10 = sum * LAMP_CH_MA * 10U / 255U, q10 = LAMP_LED_COUNT * LAMP_QUIESCENT_X10_MA, cap10 = LAMP_BUDGET_MA * 10U;
    l->scale_permille = 1000;
    if (led10 + q10 > cap10) {
        l->scale_permille = (uint16_t)((cap10 > q10 ? cap10 - q10 : 0) * 1000U / led10);
        for (size_t i = 0; i < LAMP_LED_COUNT; i++) l->px[i] = scale(l->px[i], l->scale_permille);
        sum = 0;
        for (size_t i = 0; i < LAMP_LED_COUNT; i++) sum += (uint32_t)l->px[i].r + l->px[i].g + l->px[i].b;
        led10 = sum * LAMP_CH_MA * 10U / 255U;
    }
    l->est_ma = (uint16_t)((led10 + q10) / 10U);
}

size_t lamp_encode(const lamp_t *l, uint16_t *out, size_t cap)
{
    size_t need = (size_t)LAMP_LED_COUNT * 24U + LAMP_RESET_SLOTS, k = 0;
    if (cap < need) return 0;
    for (size_t i = 0; i < LAMP_LED_COUNT; i++) {
        const uint8_t bytes[3] = {l->px[i].g, l->px[i].r, l->px[i].b};
        for (int by = 0; by < 3; by++)
            for (int bit = 7; bit >= 0; bit--) out[k++] = ((bytes[by] >> bit) & 1) ? LAMP_T1H_TICKS : LAMP_T0H_TICKS;
    }
    for (size_t i = 0; i < LAMP_RESET_SLOTS; i++) out[k++] = 0;
    return k;
}
