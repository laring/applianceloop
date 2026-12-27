#ifndef LIT_CORE_H
#define LIT_CORE_H
/* 氛围灯核心：模式与亮度状态机、按键长短按、效果渲染、电流限幅、灯珠数据编码。无硬件依赖，可在主机上单元测试。 */
#include <stddef.h>
#include <stdint.h>
#include "button.h"
#include "lamp_config.h"

typedef enum { LAMP_OFF = 0, LAMP_WARM, LAMP_COOL, LAMP_BREATHE, LAMP_RAINBOW, LAMP_MODE_COUNT } lamp_mode_t;
typedef struct { uint8_t r, g, b; } rgb_t;

typedef struct {
    lamp_mode_t mode;
    uint8_t level;                    /* 亮度档 0..2 */
    rgb_t px[LAMP_LED_COUNT];         /* 当前帧（已含亮度与限幅） */
    uint16_t scale_permille;          /* 电流限幅缩放，1000 = 未限幅 */
    uint16_t est_ma;                  /* 估算总电流 mA */
    /* 内部状态 */
    button_t btn;                     /* 共享按键模块：去抖、短按、长按 */
    uint32_t t_ms;
} lamp_t;

void lamp_init(lamp_t *l);
void lamp_step(lamp_t *l, uint32_t dt_ms, uint8_t button_raw);    /* 按键与时间 */
void lamp_render(lamp_t *l);                                        /* 生成 px 并做电流限幅 */
size_t lamp_encode(const lamp_t *l, uint16_t *out, size_t cap);    /* px → 定时器比较值（GRB，高位在前）+ 复位间隔；cap 不足返回 0 */
#endif
