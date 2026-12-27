#ifndef BUTTON_H
#define BUTTON_H
/* 共享按键模块：去抖 + 事件（按下 / 短按 / 长按）。无硬件依赖，可在主机上单元测试。 */
#include <stdint.h>

enum { BTN_EV_NONE = 0, BTN_EV_PRESS = 1, BTN_EV_SHORT = 2, BTN_EV_LONG = 4 };

typedef struct {
    uint8_t level;                 /* 去抖后的电平：1 = 按下 */
    uint8_t long_fired;            /* 本次按压是否已触发长按 */
    uint16_t debounce_ms, long_ms; /* long_ms = 0 表示不检测长按 */
    uint16_t cnt_ms, held_ms;
} button_t;

void button_init(button_t *b, uint16_t debounce_ms, uint16_t long_ms);
/* 推进 dt_ms；raw 为未去抖的原始电平（1 = 按下）。返回本次产生的事件位：
 *  BTN_EV_PRESS  去抖后的按下沿
 *  BTN_EV_SHORT  在长按阈值之前释放（已触发过长按的那次按压不再产生短按）
 *  BTN_EV_LONG   按住达到长按阈值，每次按压只触发一次 */
uint8_t button_step(button_t *b, uint32_t dt_ms, uint8_t raw);
#endif
