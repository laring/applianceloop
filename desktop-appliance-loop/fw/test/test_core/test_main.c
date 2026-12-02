#include <unity.h>
#include "lit_core.h"
#include "lit_config.h"

static lit_core_t c;
static lit_inputs_t in;

void setUp(void)    { lit_core_init(&c); in.button_raw = 0; in.fault_n = 1; in.tach_pulses = 0; }
void tearDown(void) {}

/* 推进 ms 毫秒；every>0 时每 every ms 给一个测速脉冲 */
static void run(uint32_t ms, uint32_t every)
{
    for (uint32_t i = 1; i <= ms; i++) {
        in.tach_pulses = (every && (i % every) == 0) ? 1 : 0;
        lit_core_step(&c, 1, &in);
    }
    in.tach_pulses = 0;
}
static void press(void)
{
    in.button_raw = 1; run(LIT_BTN_DEBOUNCE_MS + 5, 10);
    in.button_raw = 0; run(LIT_BTN_DEBOUNCE_MS + 5, 10);
}
static const lit_outputs_t *o(void) { return lit_core_outputs(&c); }

void test_boot_is_off_and_safe(void)
{
    TEST_ASSERT_EQUAL(LIT_STATE_OFF, o()->state);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
    TEST_ASSERT_EQUAL(0, o()->duty_permille);
    TEST_ASSERT_EQUAL(0, o()->led_on);
    run(10000, 0);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
    TEST_ASSERT_EQUAL(LIT_STATE_OFF, o()->state);
}

void test_button_cycles_levels_and_off(void)
{
    press(); TEST_ASSERT_EQUAL(LIT_STATE_LOW,  o()->state); TEST_ASSERT_EQUAL(1, o()->fan_en);
    press(); TEST_ASSERT_EQUAL(LIT_STATE_HIGH, o()->state);
    press(); TEST_ASSERT_EQUAL(LIT_STATE_OFF,  o()->state);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
    TEST_ASSERT_EQUAL(0, o()->duty_permille);
}

void test_short_glitch_is_debounced(void)
{
    in.button_raw = 1; run(LIT_BTN_DEBOUNCE_MS - 10, 10);
    in.button_raw = 0; run(50, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_OFF, o()->state);
}

void test_holding_button_triggers_only_once(void)
{
    in.button_raw = 1; run(2000, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_LOW, o()->state);
}

void test_soft_start_ramps_up_gradually(void)
{
    press();
    uint16_t early = o()->duty_permille;
    TEST_ASSERT_TRUE(early < LIT_DUTY_LOW_PERMILLE);      /* 还没到目标 */
    run(100, 10);
    TEST_ASSERT_TRUE(o()->duty_permille > early);          /* 单调上升 */
    run(2000, 10);
    TEST_ASSERT_EQUAL(LIT_DUTY_LOW_PERMILLE, o()->duty_permille);
}

void test_duty_targets_per_level(void)
{
    press(); run(2000, 10); TEST_ASSERT_EQUAL(LIT_DUTY_LOW_PERMILLE,  o()->duty_permille);
    press(); run(2000, 10); TEST_ASSERT_EQUAL(LIT_DUTY_HIGH_PERMILLE, o()->duty_permille);
}

void test_stall_after_timeout_stops_fan(void)
{
    press();                                     /* 按键期间有脉冲，stall 计时已清零 */
    run(1950, 0);                                /* REQ-004：2 s，直接用需求值，不引用配置宏 */
    TEST_ASSERT_EQUAL(LIT_STATE_LOW, o()->state);
    run(100, 0);
    TEST_ASSERT_EQUAL(LIT_STATE_FAULT, o()->state);
    TEST_ASSERT_EQUAL(LIT_FAULT_STALL, o()->fault);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
    TEST_ASSERT_EQUAL(0, o()->duty_permille);
}

void test_tach_pulses_prevent_stall(void)
{
    press();
    run(10000, 100);
    TEST_ASSERT_EQUAL(LIT_STATE_LOW, o()->state);
}

void test_overcurrent_latches_fault(void)
{
    press(); run(500, 10);
    in.fault_n = 0; run(LIT_OC_DEBOUNCE_MS + 5, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_FAULT, o()->state);
    TEST_ASSERT_EQUAL(LIT_FAULT_OVERCURRENT, o()->fault);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
}

void test_overcurrent_glitch_is_ignored(void)
{
    press(); run(500, 10);
    in.fault_n = 0; run(LIT_OC_DEBOUNCE_MS - 20, 10);
    in.fault_n = 1; run(500, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_LOW, o()->state);
}

void test_fault_clears_only_when_source_gone(void)
{
    press(); run(500, 10);
    in.fault_n = 0; run(LIT_OC_DEBOUNCE_MS + 5, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_FAULT, o()->state);
    press();                                      /* 故障标志仍有效：不得清除 */
    TEST_ASSERT_EQUAL(LIT_STATE_FAULT, o()->state);
    in.fault_n = 1; press();
    TEST_ASSERT_EQUAL(LIT_STATE_OFF, o()->state);
    TEST_ASSERT_EQUAL(0, o()->fan_en);
}

static int count_rising(uint32_t ms, uint8_t *final_led)
{
    int edges = 0; uint8_t prev = o()->led_on;
    for (uint32_t i = 1; i <= ms; i++) {
        in.tach_pulses = (i % 10 == 0);
        lit_core_step(&c, 1, &in);
        if (!prev && o()->led_on) edges++;
        prev = o()->led_on;
    }
    in.tach_pulses = 0;
    *final_led = prev;
    return edges;
}

void test_led_flashes_n_times_then_steady(void)
{
    uint8_t fin;
    in.button_raw = 1; lit_core_step(&c, LIT_BTN_DEBOUNCE_MS, &in);   /* 去抖完成，触发 LOW */
    in.button_raw = 0;
    TEST_ASSERT_EQUAL(LIT_STATE_LOW, o()->state);
    TEST_ASSERT_EQUAL(1, count_rising(3000, &fin)); TEST_ASSERT_EQUAL(1, fin);

    in.button_raw = 1; lit_core_step(&c, LIT_BTN_DEBOUNCE_MS, &in); in.button_raw = 0;
    TEST_ASSERT_EQUAL(LIT_STATE_HIGH, o()->state);
    TEST_ASSERT_EQUAL(2, count_rising(3000, &fin)); TEST_ASSERT_EQUAL(1, fin);
}

void test_led_off_when_fan_off_and_fast_blink_on_fault(void)
{
    press(); run(500, 10);
    in.fault_n = 0; run(LIT_OC_DEBOUNCE_MS + 5, 10);
    TEST_ASSERT_EQUAL(LIT_STATE_FAULT, o()->state);
    int edges = 0; uint8_t prev = o()->led_on;
    for (int i = 0; i < 1000; i++) { lit_core_step(&c, 1, &in); if (!prev && o()->led_on) edges++; prev = o()->led_on; }
    TEST_ASSERT_TRUE(edges >= 4 && edges <= 6);          /* 约 5 Hz */
    in.fault_n = 1; press();
    TEST_ASSERT_EQUAL(0, o()->led_on);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_boot_is_off_and_safe);
    RUN_TEST(test_button_cycles_levels_and_off);
    RUN_TEST(test_short_glitch_is_debounced);
    RUN_TEST(test_holding_button_triggers_only_once);
    RUN_TEST(test_soft_start_ramps_up_gradually);
    RUN_TEST(test_duty_targets_per_level);
    RUN_TEST(test_stall_after_timeout_stops_fan);
    RUN_TEST(test_tach_pulses_prevent_stall);
    RUN_TEST(test_overcurrent_latches_fault);
    RUN_TEST(test_overcurrent_glitch_is_ignored);
    RUN_TEST(test_fault_clears_only_when_source_gone);
    RUN_TEST(test_led_flashes_n_times_then_steady);
    RUN_TEST(test_led_off_when_fan_off_and_fast_blink_on_fault);
    return UNITY_END();
}
