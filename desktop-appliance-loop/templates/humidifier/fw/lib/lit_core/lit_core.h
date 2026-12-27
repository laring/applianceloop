#ifndef LIT_CORE_H
#define LIT_CORE_H
/* 加湿器核心：雾化启停、缺水保护（交流水位检测）、传感器失效保护、过流保护、自动关闭。
 * 无硬件依赖，可在主机上单元测试。安全原则：任何无法确认有水的情况都按缺水处理，且故障锁存，须人工确认后才能重新启动。 */
#include <stdint.h>
#include "button.h"
#include "humi_config.h"

typedef enum {
    HUMI_OFF = 0,
    HUMI_STARTING,        /* 已按键，等待水位确认，雾化保持关闭 */
    HUMI_LOW,             /* 低档：间歇雾化 */
    HUMI_HIGH,            /* 高档：连续雾化 */
    HUMI_FAULT_DRY,       /* 缺水（锁存） */
    HUMI_FAULT_SENSOR,    /* 传感器开路/短路/采样中断（锁存） */
    HUMI_FAULT_OC         /* 雾化模块过流（锁存） */
} humi_state_t;

typedef struct {
    uint8_t button_raw;   /* 1 = 按下（未去抖） */
    uint8_t fault_n;      /* 1 = 无故障；0 = 限流开关报故障 */
    uint8_t sample_valid; /* 本步有新的水位读数 */
    uint16_t adc_pos;     /* 正向脉冲读数（读节点 B） */
    uint16_t adc_neg;     /* 反向脉冲读数（读节点 A） */
} humi_inputs_t;

typedef struct {
    humi_state_t state;
    uint8_t mist_en;      /* 1 = 雾化模块供电 */
    uint8_t sensing;      /* 1 = 需要硬件层按周期做水位检测（关机时不检测，减少电极电解） */
    uint8_t led_run, led_warn;
} humi_outputs_t;

typedef struct {
    humi_outputs_t out;
    button_t btn;
    uint8_t wet_cnt, dry_cnt, wet_ok;
    uint32_t t_ms, no_sample_ms, start_ms, run_ms, cycle_ms, oc_ms;
} humi_t;

void humi_init(humi_t *h);
void humi_step(humi_t *h, uint32_t dt_ms, const humi_inputs_t *in);
#endif
