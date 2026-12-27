#include <unity.h>
#include "lit_core.h"

/* 模拟硬件层：只有 sensing=1 时才按周期产生水位读数（与 main.c 的行为一致）；starve=1 模拟采样中断 */
static humi_t h;
static uint32_t since;
static int starve;
static int n_samples;
static uint16_t P, N;
static uint8_t FN;
#define WET 800
#define DRY 10
#define SHORTED 2047

void setUp(void) { humi_init(&h); since = 0; starve = 0; n_samples = 0; P = N = WET; FN = 1; }
void tearDown(void) {}

static void tick(uint32_t dt, uint8_t btn)
{
    humi_inputs_t in = {btn, FN, 0, P, N};
    if (!h.out.sensing) since = HUMI_SENSE_PERIOD_MS; else since += dt;
    if (h.out.sensing && !starve && since >= HUMI_SENSE_PERIOD_MS) { in.sample_valid = 1; since = 0; n_samples++; }
    humi_step(&h, dt, &in);
}
static void run(uint32_t ms, uint8_t btn) { for (uint32_t i = 0; i < ms; i++) tick(1, btn); }
static void tap(void) { run(40, 1); run(40, 0); }
static void start_to_low(void) { tap(); run(HUMI_CONFIRM * HUMI_SENSE_PERIOD_MS + 500, 0); }   /* 有水：启动并确认 */
static void to_high(void) { start_to_low(); tap(); }

void test_boot_is_safe(void)
{
    TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en); TEST_ASSERT_EQUAL(0, h.out.sensing);
    run(10000, 0); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_mist_stays_off_until_water_is_confirmed(void)            /* REQ-006：未拿到足够次数的有水读数前，雾化必须关闭 */
{
    tap();
    TEST_ASSERT_EQUAL(HUMI_STARTING, h.out.state); TEST_ASSERT_EQUAL(1, h.out.sensing);
    int i = 0;
    while (h.out.state == HUMI_STARTING && i++ < 10000) {
        tick(1, 0);
        if (n_samples < (int)HUMI_CONFIRM) TEST_ASSERT_EQUAL(0, h.out.mist_en);
    }
    TEST_ASSERT_TRUE(h.out.state == HUMI_LOW || h.out.state == HUMI_HIGH);
    TEST_ASSERT_TRUE(n_samples >= (int)HUMI_CONFIRM);
}

void test_start_without_water_faults_and_never_mists(void)
{
    P = N = DRY; tap();
    for (int i = 0; i < 6000; i++) { tick(1, 0); TEST_ASSERT_EQUAL(0, h.out.mist_en); }
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state);
}

void test_start_without_any_sample_is_sensor_fault(void)           /* 无法确认水位 → 按故障处理 */
{
    starve = 1; tap(); run(HUMI_START_CHECK_MS + 200, 0);
    TEST_ASSERT_EQUAL(HUMI_FAULT_SENSOR, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_dry_stops_mist_within_5_seconds(void)                    /* REQ-003：直接用需求值 5000 ms，不引用配置宏 */
{
    to_high(); run(2000, 0); TEST_ASSERT_EQUAL(1, h.out.mist_en);
    P = N = DRY;
    int ms = 0;
    while (h.out.mist_en && ms < 20000) { tick(1, 0); ms++; }
    TEST_ASSERT_TRUE_MESSAGE(ms <= 5000, "缺水后超过 5 s 才停雾化");
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state);
}

void test_single_dry_sample_does_not_stop_mist(void)
{
    to_high(); run(1000, 0); P = N = DRY; run(HUMI_SENSE_PERIOD_MS, 0); P = N = WET; run(8000, 0);
    TEST_ASSERT_EQUAL(HUMI_HIGH, h.out.state);
}

void test_one_polarity_low_counts_as_dry(void)                     /* 单边断线 */
{
    to_high(); run(1000, 0); N = DRY; run(5000, 0);
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_shorted_electrodes_are_sensor_fault(void)                /* REQ-005 */
{
    to_high(); run(1000, 0); P = SHORTED; run(1500, 0);
    TEST_ASSERT_EQUAL(HUMI_FAULT_SENSOR, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_sampling_stall_stops_mist_within_5_seconds(void)         /* 采样中断超时 */
{
    to_high(); run(1000, 0); starve = 1;
    int ms = 0;
    while (h.out.mist_en && ms < 20000) { tick(1, 0); ms++; }
    TEST_ASSERT_TRUE(ms <= 5000);
    TEST_ASSERT_EQUAL(HUMI_FAULT_SENSOR, h.out.state);
}

void test_dry_fault_is_latched_and_needs_water_and_button(void)
{
    to_high(); run(1000, 0); P = N = DRY; run(5000, 0);
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state);
    tap();                                                            /* 仍缺水：按键不能解除 */
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state);
    P = N = WET; run(6000, 0);                                        /* 加水后不会自动恢复 */
    TEST_ASSERT_EQUAL(HUMI_FAULT_DRY, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
    tap();                                                            /* 有水 + 按键：回到关机 */
    TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state);
    run(20000, 0); TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);   /* 不自动重启 */
}

void test_low_level_pulses_mist_on_and_off(void)
{
    start_to_low();
    int prev = h.out.mist_en, phase = 0, on = 0, off = 0;
    for (int i = 0; i < 60000; i++) {                                 /* 先等第一次关断，再量完整的一个关段和一个开段 */
        tick(1, 0);
        int cur = h.out.mist_en;
        if (phase == 0) { if (prev && !cur) { phase = 1; off = 1; } }
        else if (phase == 1) { if (!cur) off++; else { phase = 2; on = 1; } }
        else { if (cur) on++; else break; }
        prev = cur;
    }
    TEST_ASSERT_UINT_WITHIN(150, HUMI_LOW_OFF_MS, off);
    TEST_ASSERT_UINT_WITHIN(150, HUMI_LOW_ON_MS, on);
}

void test_high_level_is_continuous(void)
{
    to_high();
    for (int i = 0; i < 8000; i++) { tick(1, 0); TEST_ASSERT_EQUAL(1, h.out.mist_en); }
}

void test_short_press_cycles_low_high_off(void)
{
    start_to_low(); TEST_ASSERT_EQUAL(HUMI_LOW, h.out.state);
    tap(); TEST_ASSERT_EQUAL(HUMI_HIGH, h.out.state);
    tap(); TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en); TEST_ASSERT_EQUAL(0, h.out.sensing);
}

void test_long_press_turns_off(void)
{
    to_high(); run(1500, 1); run(100, 0);
    TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_auto_off_after_configured_time(void)
{
    to_high();
    for (uint32_t t = 0; t < HUMI_AUTO_OFF_MS + 10000UL && h.out.state == HUMI_HIGH; t += 1000) {   /* 1 s 步长，每步一个有水读数 */
        humi_inputs_t in = {0, FN, 1, P, N};
        humi_step(&h, 1000, &in);
    }
    TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
}

void test_overcurrent_latches_and_clears_only_when_flag_released(void)
{
    to_high(); run(500, 0); FN = 0; run(HUMI_OC_DEBOUNCE_MS + 20, 0);
    TEST_ASSERT_EQUAL(HUMI_FAULT_OC, h.out.state); TEST_ASSERT_EQUAL(0, h.out.mist_en);
    tap(); TEST_ASSERT_EQUAL(HUMI_FAULT_OC, h.out.state);             /* 标志仍有效：不能解除 */
    FN = 1; tap(); TEST_ASSERT_EQUAL(HUMI_OFF, h.out.state);
}

void test_overcurrent_glitch_is_ignored(void)
{
    to_high(); run(500, 0); FN = 0; run(20, 0); FN = 1; run(2000, 0);
    TEST_ASSERT_EQUAL(HUMI_HIGH, h.out.state);
}

void test_sensing_only_when_not_off(void)                          /* 关机时不检测，减少电极电解 */
{
    run(5000, 0); TEST_ASSERT_EQUAL(0, h.out.sensing);
    tap(); TEST_ASSERT_EQUAL(1, h.out.sensing);
}

void test_warning_led_patterns(void)
{
    P = N = DRY; tap(); run(5000, 0);
    int edges = 0; uint8_t prev = h.out.led_warn;
    for (int i = 0; i < 1000; i++) { tick(1, 0); if (!prev && h.out.led_warn) edges++; prev = h.out.led_warn; }
    TEST_ASSERT_TRUE(edges >= 4 && edges <= 6);                       /* 缺水：约 5 Hz 快闪 */
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_boot_is_safe); RUN_TEST(test_mist_stays_off_until_water_is_confirmed);
    RUN_TEST(test_start_without_water_faults_and_never_mists); RUN_TEST(test_start_without_any_sample_is_sensor_fault);
    RUN_TEST(test_dry_stops_mist_within_5_seconds); RUN_TEST(test_single_dry_sample_does_not_stop_mist);
    RUN_TEST(test_one_polarity_low_counts_as_dry); RUN_TEST(test_shorted_electrodes_are_sensor_fault);
    RUN_TEST(test_sampling_stall_stops_mist_within_5_seconds); RUN_TEST(test_dry_fault_is_latched_and_needs_water_and_button);
    RUN_TEST(test_low_level_pulses_mist_on_and_off); RUN_TEST(test_high_level_is_continuous);
    RUN_TEST(test_short_press_cycles_low_high_off); RUN_TEST(test_long_press_turns_off);
    RUN_TEST(test_auto_off_after_configured_time); RUN_TEST(test_overcurrent_latches_and_clears_only_when_flag_released);
    RUN_TEST(test_overcurrent_glitch_is_ignored); RUN_TEST(test_sensing_only_when_not_off); RUN_TEST(test_warning_led_patterns);
    return UNITY_END();
}
