#include "lit_core.h"
#include "unity.h"

static humidifier_t unit;
static uint32_t now;

void setUp(void)
{
    unit = (humidifier_t){0};
    now = 0;
}

void tearDown(void) { }

static bool tick(bool source, bool water, bool reed, bool fault_ok, bool button)
{
    now += 30;
    return humidifier_step(&unit, now, 600000, source, water, reed, fault_ok, button);
}

static void start(void)
{
    TEST_ASSERT_FALSE(tick(true, true, true, true, false));
    TEST_ASSERT_FALSE(tick(true, true, true, true, false));
    TEST_ASSERT_FALSE(tick(true, true, true, true, true));
    TEST_ASSERT_TRUE(tick(true, true, true, true, true));
}

static void test_source_requires_valid_sink_and_current(void)
{
    TEST_ASSERT_TRUE(humidifier_source_ok(0x10, 0x80));
    TEST_ASSERT_TRUE(humidifier_source_ok(0x30, 0xA0));
    TEST_ASSERT_FALSE(humidifier_source_ok(0x00, 0x80));
    TEST_ASSERT_FALSE(humidifier_source_ok(0x20, 0x80));
    TEST_ASSERT_FALSE(humidifier_source_ok(0x30, 0x00));
    TEST_ASSERT_FALSE(humidifier_source_ok(0x30, 0xC0));
    TEST_ASSERT_FALSE(humidifier_source_ok(0x3E, 0x80));
}

static void test_water_fails_closed_without_calibration_or_valid_sample(void)
{
    TEST_ASSERT_FALSE(humidifier_wet(true, false, 8000, 2000));
    TEST_ASSERT_FALSE(humidifier_wet(false, true, 8000, 2000));
    TEST_ASSERT_FALSE(humidifier_wet(true, true, 1999, 2000));
    TEST_ASSERT_TRUE(humidifier_wet(true, true, 2000, 2000));
}

static void test_boot_with_held_button_requires_release(void)
{
    for (unsigned i = 0; i < 10; ++i) TEST_ASSERT_FALSE(tick(true, true, true, true, true));
    start();
}

static void test_dry_out_stops_and_refill_does_not_restart(void)
{
    start();
    TEST_ASSERT_FALSE(tick(true, false, true, true, true));
    for (unsigned i = 0; i < 10; ++i) TEST_ASSERT_FALSE(tick(true, true, true, true, true));
    start();
}

static void test_open_float_stops_even_if_capacitance_says_wet(void)
{
    start();
    TEST_ASSERT_FALSE(tick(true, true, false, true, true));
}

static void test_usb_downgrade_stops_running(void)
{
    start();
    TEST_ASSERT_FALSE(tick(false, true, true, true, true));
}

static void test_supply_fault_clears_arming(void)
{
    start();
    TEST_ASSERT_FALSE(tick(true, true, true, false, true));
    TEST_ASSERT_FALSE(tick(true, true, true, true, true));
}

static void test_watch_time_uses_wrap_safe_tick_difference(void)
{
    now = UINT32_MAX - 150U;
    start();
    TEST_ASSERT_TRUE(humidifier_step(&unit, unit.since + 599999U, 600000, true, true, true, true, true));
    TEST_ASSERT_FALSE(humidifier_step(&unit, unit.since + 600000U, 600000, true, true, true, true, true));
}

static void test_stop_command_and_uart_frame(void)
{
    uint8_t actual[8];
    const uint8_t expected[8] = {0x55, 0x31, 0x01, 0x03, 0x01, 0x01, 0x03, 0x8F};
    start();
    humidifier_stop(&unit);
    TEST_ASSERT_FALSE(tick(true, true, true, true, true));
    humidifier_command(actual, 1, 1, 3);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, actual, 8);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_source_requires_valid_sink_and_current);
    RUN_TEST(test_water_fails_closed_without_calibration_or_valid_sample);
    RUN_TEST(test_boot_with_held_button_requires_release);
    RUN_TEST(test_dry_out_stops_and_refill_does_not_restart);
    RUN_TEST(test_open_float_stops_even_if_capacitance_says_wet);
    RUN_TEST(test_usb_downgrade_stops_running);
    RUN_TEST(test_supply_fault_clears_arming);
    RUN_TEST(test_watch_time_uses_wrap_safe_tick_difference);
    RUN_TEST(test_stop_command_and_uart_frame);
    return UNITY_END();
}
