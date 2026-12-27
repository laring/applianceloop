#include "lit_core.h"

#define LONG_PRESS_MS 1000U
typedef enum { WS_DRY, WS_WET, WS_SHORT } ws_t;

static ws_t classify(uint16_t pos, uint16_t neg)
{
    if (pos > HUMI_TH_SHORT || neg > HUMI_TH_SHORT) return WS_SHORT;   /* 电极短路 */
    if (pos < HUMI_TH_LOW || neg < HUMI_TH_LOW) return WS_DRY;         /* 任一极性读数过低：缺水、开路或单边断线 */
    return WS_WET;
}

static void enter(humi_t *h, humi_state_t s)
{
    h->out.state = s;
    h->wet_cnt = 0; h->dry_cnt = 0; h->no_sample_ms = 0; h->oc_ms = 0;
    h->wet_ok = 0;
    if (s == HUMI_STARTING) h->start_ms = 0;
    if (s == HUMI_LOW || s == HUMI_HIGH) h->cycle_ms = 0;
    if (s == HUMI_LOW && h->run_ms == 0) h->run_ms = 1;
    if (s == HUMI_OFF) h->run_ms = 0;
}

void humi_init(humi_t *h)
{
    h->t_ms = 0; h->run_ms = 0; h->cycle_ms = 0; h->start_ms = 0;
    button_init(&h->btn, 20, LONG_PRESS_MS);
    enter(h, HUMI_OFF);
    h->out.mist_en = 0; h->out.sensing = 0; h->out.led_run = 0; h->out.led_warn = 0;
}

void humi_step(humi_t *h, uint32_t dt, const humi_inputs_t *in)
{
    h->t_ms += dt;
    uint8_t ev = button_step(&h->btn, dt, in->button_raw);
    humi_state_t st = h->out.state;
    int running = (st == HUMI_LOW || st == HUMI_HIGH), checking = (st == HUMI_STARTING);
    ws_t cls = WS_WET;
    if (in->sample_valid) cls = classify(in->adc_pos, in->adc_neg);

    /* 水位采样：运行中与启动确认中，任何异常都停雾化（雾化输出在末尾统一由状态决定） */
    if (running || checking) {
        if (in->sample_valid) h->no_sample_ms = 0; else h->no_sample_ms += dt;
        if (h->no_sample_ms >= HUMI_SAMPLE_TIMEOUT_MS) { enter(h, HUMI_FAULT_SENSOR); st = h->out.state; running = checking = 0; }
    }
    if ((running || checking) && in->sample_valid) {
        if (cls == WS_SHORT) { enter(h, HUMI_FAULT_SENSOR); }
        else if (cls == WS_DRY) {
            h->wet_cnt = 0;
            if (++h->dry_cnt >= HUMI_CONFIRM) enter(h, HUMI_FAULT_DRY);
        } else {
            h->dry_cnt = 0;
            if (checking && ++h->wet_cnt >= HUMI_CONFIRM) { enter(h, HUMI_LOW); h->run_ms = 1; }
        }
        st = h->out.state; running = (st == HUMI_LOW || st == HUMI_HIGH); checking = (st == HUMI_STARTING);
    }
    if (checking) {                                   /* 启动确认超时：无法确认水位，按传感器故障处理 */
        h->start_ms += dt;
        if (h->start_ms >= HUMI_START_CHECK_MS) { enter(h, HUMI_FAULT_SENSOR); st = h->out.state; checking = 0; }
    }

    /* 过流：仅在雾化供电时计时 */
    if (running && h->out.mist_en && !in->fault_n) h->oc_ms += dt; else h->oc_ms = 0;
    if (running && h->oc_ms >= HUMI_OC_DEBOUNCE_MS) { enter(h, HUMI_FAULT_OC); st = h->out.state; running = 0; }

    /* 自动关闭 */
    if (running) {
        h->run_ms += dt;
        if (h->run_ms >= HUMI_AUTO_OFF_MS) { enter(h, HUMI_OFF); st = h->out.state; running = 0; }
    }

    /* 故障状态下记录“水位已恢复”：连续 HUMI_CONFIRM 次有水读数 */
    if ((st == HUMI_FAULT_DRY || st == HUMI_FAULT_SENSOR) && in->sample_valid) {
        if (cls == WS_WET) { if (h->wet_cnt < 255) h->wet_cnt++; } else h->wet_cnt = 0;
        h->wet_ok = (h->wet_cnt >= HUMI_CONFIRM);
    }

    /* 按键 */
    if (ev & BTN_EV_LONG) {
        if (st == HUMI_STARTING || running) enter(h, HUMI_OFF);
    } else if (ev & BTN_EV_SHORT) {
        switch (st) {
        case HUMI_OFF: enter(h, HUMI_STARTING); break;
        case HUMI_LOW: enter(h, HUMI_HIGH); break;
        case HUMI_HIGH: enter(h, HUMI_OFF); break;
        case HUMI_FAULT_DRY:
        case HUMI_FAULT_SENSOR: if (h->wet_ok) enter(h, HUMI_OFF); break;       /* 须确认有水才能解除，解除后回到关机，不自动重启 */
        case HUMI_FAULT_OC: if (in->fault_n) enter(h, HUMI_OFF); break;
        default: break;
        }
    }

    /* 输出 */
    st = h->out.state;
    h->out.sensing = (st != HUMI_OFF);
    int mist = 0;
    if (st == HUMI_HIGH) mist = 1;
    else if (st == HUMI_LOW) {
        h->cycle_ms = (h->cycle_ms + dt) % (HUMI_LOW_ON_MS + HUMI_LOW_OFF_MS);
        mist = h->cycle_ms < HUMI_LOW_ON_MS;
    }
    h->out.mist_en = (uint8_t)mist;
    uint8_t fast = (h->t_ms / 100U) % 2U, slow = (h->t_ms / 500U) % 2U;
    h->out.led_run = (st == HUMI_HIGH) ? 1 : (st == HUMI_LOW) ? slow : (st == HUMI_STARTING) ? fast : 0;
    h->out.led_warn = (st == HUMI_FAULT_DRY) ? fast : (st == HUMI_FAULT_SENSOR) ? slow : (st == HUMI_FAULT_OC) ? 1 : 0;
}
