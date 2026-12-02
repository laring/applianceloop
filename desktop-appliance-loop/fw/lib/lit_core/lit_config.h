#ifndef LIT_CONFIG_H
#define LIT_CONFIG_H
/* lit 桌面风扇 · 固件参数
 * 标"待验证"的值均为占位，须选定风扇并实测后确认。 */

/* 两档风速（低 / 高）占空比（千分比）。LOW 是日常主用档，须不低于所选风扇的可靠启动占空比，
 * 并在噪声与风量之间折中——待实测 */
#define LIT_DUTY_LOW_PERMILLE    400
#define LIT_DUTY_HIGH_PERMILLE  1000

/* 软启动/软变速斜率：每毫秒变化的千分比。1 → 0 到满速约 1 s——待验证 */
#define LIT_RAMP_PERMILLE_PER_MS   1

/* 按键去抖时间 */
#define LIT_BTN_DEBOUNCE_MS       20

/* REQ-004：风扇使能后连续 2 s 没有测速脉冲，判为堵转 */
#define LIT_STALL_TIMEOUT_MS    2000

/* REQ-005：FAULT_N（低有效，开漏）持续多久判为过流。开关自带约 9 ms 去抖（数据表），
 * 此值为固件额外去抖——待实测 */
#define LIT_OC_DEBOUNCE_MS        50

/* LED 指示（Q16）：切档后闪 N 次再常亮；故障时快闪 */
#define LIT_LED_FLASH_ON_MS      150
#define LIT_LED_FLASH_OFF_MS     150
#define LIT_LED_FAULT_HALF_MS    100

#endif
