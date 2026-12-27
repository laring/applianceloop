#include <unity.h>
#include "button.h"

static button_t b;
void setUp(void) { button_init(&b, 20, 800); }
void tearDown(void) {}

/* 推进 ms 毫秒，返回期间累计的事件位，并统计各事件次数 */
static int n_press, n_short, n_long;
static void run(uint32_t ms, uint8_t raw)
{
    for (uint32_t i = 0; i < ms; i++) {
        uint8_t ev = button_step(&b, 1, raw);
        n_press += !!(ev & BTN_EV_PRESS); n_short += !!(ev & BTN_EV_SHORT); n_long += !!(ev & BTN_EV_LONG);
    }
}
static void reset_counts(void) { n_press = n_short = n_long = 0; }

void test_press_fires_once_after_debounce(void)
{
    reset_counts();
    run(19, 1); TEST_ASSERT_EQUAL(0, n_press);      /* 去抖时间内不触发 */
    run(1, 1);  TEST_ASSERT_EQUAL(1, n_press);
    run(2000, 1); TEST_ASSERT_EQUAL(1, n_press);    /* 一直按着不重复触发 */
}

void test_glitch_shorter_than_debounce_is_ignored(void)
{
    reset_counts(); run(10, 1); run(50, 0);
    TEST_ASSERT_EQUAL(0, n_press); TEST_ASSERT_EQUAL(0, n_short);
}

void test_short_press_fires_on_release(void)
{
    reset_counts(); run(100, 1); TEST_ASSERT_EQUAL(0, n_short);   /* 按着时还不算短按 */
    run(100, 0); TEST_ASSERT_EQUAL(1, n_short); TEST_ASSERT_EQUAL(0, n_long);
}

void test_long_press_fires_once_and_suppresses_short(void)
{
    reset_counts(); run(5000, 1); run(100, 0);
    TEST_ASSERT_EQUAL(1, n_long);                   /* 按住 5 s 只触发一次 */
    TEST_ASSERT_EQUAL(0, n_short);                  /* 长按之后释放不算短按 */
}

void test_second_press_after_long_press_works(void)
{
    reset_counts(); run(1000, 1); run(100, 0); run(100, 1); run(100, 0);
    TEST_ASSERT_EQUAL(1, n_long); TEST_ASSERT_EQUAL(1, n_short); TEST_ASSERT_EQUAL(2, n_press);
}

void test_long_threshold_is_respected(void)
{
    /* 去抖通过的那一步本身算按住的第 1 毫秒：第 20 步确认按下，第 20+800-1=819 步达到 800 ms */
    reset_counts(); run(20 + 798, 1); TEST_ASSERT_EQUAL(0, n_long);
    run(1, 1); TEST_ASSERT_EQUAL(1, n_long);
}

void test_long_disabled_when_long_ms_is_zero(void)
{
    button_init(&b, 20, 0); reset_counts(); run(5000, 1); run(100, 0);
    TEST_ASSERT_EQUAL(0, n_long); TEST_ASSERT_EQUAL(1, n_short);
}

void test_long_update_does_not_wrap(void)
{
    button_init(&b, 20, 800);
    TEST_ASSERT_EQUAL(BTN_EV_PRESS | BTN_EV_LONG, button_step(&b, 65536, 1));
    TEST_ASSERT_EQUAL(BTN_EV_NONE, button_step(&b, 65536, 1));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_long_update_does_not_wrap);
    RUN_TEST(test_press_fires_once_after_debounce); RUN_TEST(test_glitch_shorter_than_debounce_is_ignored);
    RUN_TEST(test_short_press_fires_on_release); RUN_TEST(test_long_press_fires_once_and_suppresses_short);
    RUN_TEST(test_second_press_after_long_press_works); RUN_TEST(test_long_threshold_is_respected);
    RUN_TEST(test_long_disabled_when_long_ms_is_zero);
    return UNITY_END();
}
