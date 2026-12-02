# lit 桌面风扇固件

目标 MCU：STM32C011F6P6。结构：业务逻辑与硬件分离。

```
lib/lit_core/   可移植核心（状态机、去抖、软启动、堵转/过流、LED 图案），无硬件依赖
src/            硬件层：时钟、TIM3 PWM、TIM14 测速、IWDG、主循环
include/        board_pins.h（由 scripts/gen_pins.py 从 spec 生成）、HAL 配置
test/           主机单元测试（Unity）
data/           STM32C011F6 TSSOP20 引脚与复用功能表
tools/          链接脚本、独立编译脚本
```

## 常用命令
```bash
python scripts/gen_pins.py            # 校验引脚并生成 board_pins.h
pio test -d fw -e native              # 主机单元测试（PlatformIO）
sh fw/tools/arm_build_check.sh        # 不依赖 PlatformIO 的 ARM 编译检查
pio run -d fw                         # PlatformIO 构建（本仓库未在 PlatformIO 环境验证）
```

## 行为
| 状态 | 进入 | 输出 |
|---|---|---|
| 关机 | 上电默认；高档再按键 | 风扇使能关，占空比 0，LED 灭 |
| 低 / 高 | 按键循环：关 → 低 → 高 → 关 | 使能开；占空比软启动到 40% / 100%（占位值）；LED 闪 1 / 2 次后常亮 |
| 故障 | 连续 2 s 无测速脉冲（堵转），或 FAULT_N 低持续 50 ms（过流，占位值） | 使能关，占空比 0，LED 5 Hz 快闪；锁存 |
| 清故障 | 故障源消失（FAULT_N 为高）后按键 | 回到关机，需再按键启动 |

## 占位与假设（须实物验证）
- 档位占空比、软启动斜率、过流去抖时间
- LED 极性（假设高点亮）、风扇 PWM 极性与频率；FAN_EN 使能极性已核对为高有效（TPS2051C 数据表）
- FAN_EN 引脚在复位到固件初始化之间处于高阻，需外部电阻保证默认关断（原理图已放 R5 下拉；使能高有效已核对）
- 未用引脚保持复位默认的模拟输入状态（待数据表核对）
- 时钟配置为 48 MHz（HSI，1 个等待周期），实物未验证
