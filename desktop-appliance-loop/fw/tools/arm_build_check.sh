#!/bin/sh
# 不依赖 PlatformIO 的独立编译检查：ST 官方 HAL + CMSIS + arm-none-eabi-gcc
# 用法: sh fw/tools/arm_build_check.sh      （首次会从 GitHub 克隆 ST 官方库到 $ST_DIR，默认 /tmp/st）
set -e
if [ -n "${IIINNOW_PIPELINE_WORKSPACE:-}" ]; then
  FW="$IIINNOW_PIPELINE_WORKSPACE/fw"
else
  FW="$(cd "$(dirname "$0")/.." && pwd)"
fi
ST="${ST_DIR:-/tmp/st}"
[ -d "$ST" ] || mkdir -p "$ST"
for r in stm32c0xx_hal_driver cmsis_device_c0 cmsis-core; do
  if [ ! -d "$ST/$r" ]; then          # 原子写入：先克隆到临时目录再整体改名，并行任务不会互相踩
    t="$ST/.$r.$$"
    git clone --depth 1 -q "https://github.com/STMicroelectronics/$r.git" "$t" && { mv -T "$t" "$ST/$r" 2>/dev/null || rm -rf "$t"; }
  fi
done
HAL="$ST/stm32c0xx_hal_driver"; DEV="$ST/cmsis_device_c0"; CORE="$ST/cmsis-core/CMSIS/Core"
OUT="${OUT_DIR:-/tmp/lit_fw_build}"
[ -d "$OUT" ] || mkdir "$OUT"
"${IIINNOW_PIPELINE_PYTHON:-python3}" "$FW/../scripts/gen_pins.py" >/dev/null
BASE="-mcpu=cortex-m0plus -mthumb -Os -g -ffunction-sections -fdata-sections -DSTM32C011xx -DUSE_HAL_DRIVER"
EXTRA_HAL=""
for module in "$@"; do
  case "$module" in
    adc) BASE="$BASE -DHAL_ADC_MODULE_ENABLED"; EXTRA_HAL="$EXTRA_HAL hal_adc hal_adc_ex" ;;
    i2c) BASE="$BASE -DHAL_I2C_MODULE_ENABLED"; EXTRA_HAL="$EXTRA_HAL hal_i2c hal_i2c_ex" ;;
    uart) BASE="$BASE -DHAL_UART_MODULE_ENABLED"; EXTRA_HAL="$EXTRA_HAL hal_uart hal_uart_ex" ;;
    *) echo "未知 HAL 模块: $module" >&2; exit 2 ;;
  esac
done
CF_OWN="$BASE -Wall -Wextra -Werror"   # 我们自己的代码：零警告
CF_VENDOR="$BASE -w"                   # ST 厂商代码：不报其警告
INC="-I$FW/include -I$FW/lib/lit_core -I$HAL/Inc -I$DEV/Include -I$CORE/Include"
OWN="$FW/src/main.c $FW/src/stm32c0xx_it.c $FW/lib/lit_core/lit_core.c"
if [ -f "$FW/lib/common/button.c" ]; then
  INC="$INC -I$FW/lib/common"
  OWN="$OWN $FW/lib/common/button.c"
fi
SRCS="$DEV/Source/Templates/system_stm32c0xx.c"
for f in hal hal_cortex hal_rcc hal_rcc_ex hal_gpio hal_tim hal_tim_ex hal_iwdg hal_flash hal_flash_ex hal_pwr hal_pwr_ex hal_dma hal_dma_ex $EXTRA_HAL; do
  SRCS="$SRCS $HAL/Src/stm32c0xx_$f.c"
done
OBJS=""
for s in $OWN; do
  o="$OUT/$(basename "$s" .c).o"
  arm-none-eabi-gcc $CF_OWN $INC -c "$s" -o "$o"
  OBJS="$OBJS $o"
done
for s in $SRCS; do
  o="$OUT/$(basename "$s" .c).o"
  arm-none-eabi-gcc $CF_VENDOR $INC -c "$s" -o "$o"
  OBJS="$OBJS $o"
done
arm-none-eabi-gcc $CF_VENDOR -c "$DEV/Source/Templates/gcc/startup_stm32c011xx.s" -o "$OUT/startup.o"
if ! arm-none-eabi-gcc -mcpu=cortex-m0plus -mthumb -specs=nano.specs -specs=nosys.specs \
  -T "$FW/tools/STM32C011F6_FLASH.ld" -Wl,--gc-sections -Wl,-Map="$OUT/lit.map" \
  "$OUT/startup.o" $OBJS -o "$OUT/lit.elf" >"$OUT/link.log" 2>&1; then
  cat "$OUT/link.log"; exit 1
fi
arm-none-eabi-size "$OUT/lit.elf"
echo "ELF: $OUT/lit.elf"
