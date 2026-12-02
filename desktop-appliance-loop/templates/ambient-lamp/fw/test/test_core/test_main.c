#include <unity.h>
#include "lit_core.h"

static lamp_t l;
void setUp(void) { lamp_init(&l); }
void tearDown(void) {}

static void run(uint32_t ms, uint8_t btn) { for (uint32_t i = 0; i < ms; i++) lamp_step(&l, 1, btn); }
static void tap(void) { run(40, 1); run(40, 0); }
static int lit(void) { for (size_t i = 0; i < LAMP_LED_COUNT; i++) if (l.px[i].r | l.px[i].g | l.px[i].b) return 1; return 0; }

void test_boot_is_off(void) { lamp_render(&l); TEST_ASSERT_EQUAL(LAMP_OFF, l.mode); TEST_ASSERT_FALSE(lit()); }

void test_short_press_cycles_modes(void)
{
    lamp_mode_t seq[] = {LAMP_WARM, LAMP_COOL, LAMP_BREATHE, LAMP_RAINBOW, LAMP_OFF};
    for (int i = 0; i < 5; i++) { tap(); TEST_ASSERT_EQUAL(seq[i], l.mode); }
}

void test_long_press_changes_level_not_mode(void)
{
    tap();                                              /* 暖白 */
    uint8_t lv = l.level;
    run(LAMP_LONG_PRESS_MS + 100, 1);
    run(5000, 1);                                       /* 同一次按压继续按着：只触发一次 */
    run(40, 0);
    TEST_ASSERT_EQUAL((lv + 1) % 3, l.level);
    TEST_ASSERT_EQUAL(LAMP_WARM, l.mode);               /* 长按释放不算短按 */
}

void test_glitch_is_debounced(void) { run(10, 1); run(50, 0); TEST_ASSERT_EQUAL(LAMP_OFF, l.mode); }

void test_current_limit_holds_budget_at_full_white(void)
{
    tap(); tap();                                       /* 冷白 */
    l.level = 2; lamp_render(&l);
    TEST_ASSERT_TRUE(l.est_ma <= LAMP_BUDGET_MA);
    TEST_ASSERT_TRUE(l.scale_permille < 1000);          /* 满亮度确实被限幅 */
}

void test_effective_brightness_meets_requirement(void)   /* REQ-004：最大有效亮度不低于 50% */
{
    tap(); tap(); l.level = 2; lamp_render(&l);
    TEST_ASSERT_TRUE(l.scale_permille >= 500);
}

void test_low_level_is_not_limited(void) { tap(); l.level = 0; lamp_render(&l); TEST_ASSERT_EQUAL(1000, l.scale_permille); }

void test_encode_length_and_reset(void)
{
    uint16_t buf[LAMP_LED_COUNT * 24 + LAMP_RESET_SLOTS];
    lamp_render(&l);
    TEST_ASSERT_EQUAL(LAMP_LED_COUNT * 24 + LAMP_RESET_SLOTS, lamp_encode(&l, buf, sizeof buf / sizeof buf[0]));
    for (size_t i = LAMP_LED_COUNT * 24; i < LAMP_LED_COUNT * 24 + LAMP_RESET_SLOTS; i++) TEST_ASSERT_EQUAL(0, buf[i]);
    TEST_ASSERT_EQUAL(0, lamp_encode(&l, buf, 10));      /* 缓冲不足 */
}

void test_encode_is_grb_msb_first(void)
{
    uint16_t buf[LAMP_LED_COUNT * 24 + LAMP_RESET_SLOTS];
    l.px[0] = (rgb_t){0x80, 0x01, 0x00};                 /* R=0x80, G=0x01, B=0 */
    lamp_encode(&l, buf, sizeof buf / sizeof buf[0]);
    for (int i = 0; i < 7; i++) TEST_ASSERT_EQUAL(LAMP_T0H_TICKS, buf[i]);   /* G 高 7 位为 0 */
    TEST_ASSERT_EQUAL(LAMP_T1H_TICKS, buf[7]);                                /* G 最低位为 1 */
    TEST_ASSERT_EQUAL(LAMP_T1H_TICKS, buf[8]);                                /* R 最高位为 1 */
    for (int i = 9; i < 16; i++) TEST_ASSERT_EQUAL(LAMP_T0H_TICKS, buf[i]);
}

void test_rainbow_varies_across_leds_and_time(void)
{
    for (int i = 0; i < 4; i++) tap();
    TEST_ASSERT_EQUAL(LAMP_RAINBOW, l.mode);
    lamp_render(&l);
    TEST_ASSERT_TRUE(l.px[0].r != l.px[LAMP_LED_COUNT / 2].r || l.px[0].g != l.px[LAMP_LED_COUNT / 2].g);
    rgb_t before = l.px[0]; run(500, 0); lamp_render(&l);
    TEST_ASSERT_TRUE(before.r != l.px[0].r || before.g != l.px[0].g || before.b != l.px[0].b);
}

void test_breathe_brightness_changes(void)
{
    for (int i = 0; i < 3; i++) tap();
    l.level = 0; uint32_t lo = 1000, hi = 0;
    for (int t = 0; t < 4000; t += 100) { run(100, 0); lamp_render(&l); uint32_t v = l.px[0].r; if (v < lo) lo = v; if (v > hi) hi = v; }
    TEST_ASSERT_TRUE(hi > lo + 10);
}

void test_off_mode_draws_only_quiescent(void)
{
    lamp_render(&l);
    TEST_ASSERT_TRUE(l.est_ma <= (LAMP_LED_COUNT * LAMP_QUIESCENT_X10_MA + 9) / 10);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_boot_is_off); RUN_TEST(test_short_press_cycles_modes); RUN_TEST(test_long_press_changes_level_not_mode);
    RUN_TEST(test_glitch_is_debounced); RUN_TEST(test_current_limit_holds_budget_at_full_white);
    RUN_TEST(test_effective_brightness_meets_requirement); RUN_TEST(test_low_level_is_not_limited);
    RUN_TEST(test_encode_length_and_reset); RUN_TEST(test_encode_is_grb_msb_first);
    RUN_TEST(test_rainbow_varies_across_leds_and_time); RUN_TEST(test_breathe_brightness_changes); RUN_TEST(test_off_mode_draws_only_quiescent);
    return UNITY_END();
}
