# 垂直工程平台 · 复现指南

本指南让你从零开始，在一台干净的 Ubuntu 机器上复现整个工程：三个品类的完整流水线、后端服务和全部检查。每一步都写明了预期结果，数字是我在沙箱里实测的。

## 0. 先看结论

| 品类 | 流水线 | 网表 | 电路板（自动布线 + DRC） | 固件测试 | 固件体积 |
|---|---|---|---|---|---|
| 桌面风扇 | 10/10 | 21 器件 / 17 网络 | 梯形板，约 200–230 段走线，DRC 0 违规 | 20 项 | Flash 6.9 KB，RAM 1.5 KB |
| 桌面氛围灯 | 10/10 | 41 器件 / 23 网络 | 圆形板 Ø70，约 390–400 段，DRC 0 违规 | 19 项 | Flash 8.0 KB，RAM 2.6 KB |
| 桌面加湿器 | 10/10 | 28 器件 / 20 网络 | 圆形板 Ø76，约 266 段，DRC 0 违规 | 26 项 | Flash 6.9 KB，RAM 1.5 KB |

服务端：接口测试 9 项通过；四个任务并行的端到端 125 秒全部通过。走线段数与过孔数每次运行略有不同（自动布线有随机性），属正常。

## 1. 环境

验证环境：Ubuntu 24.04、Python 3.12。

| 工具 | 版本 | 用途 |
|---|---|---|
| KiCad（含 pcbnew Python 模块、kicad-cli、官方符号与封装库） | 7.0.11（apt） | 摆放、导出 DSN、DRC、Gerber、STEP |
| Java | 21 | 运行 Freerouting |
| Freerouting | **v2.1.0** | 自动布线。v2.5.0 需要更新的 Java，在 Java 21 上无法启动 |
| arm-none-eabi-gcc | 13.2.1（apt） | 固件独立编译 |
| SKiDL | 3.0.0 | 用 Python 写网表、ERC |
| CadQuery | 2.8.0 | 结构装配检查、导出 STEP |
| 其他 Python 包 | 最新版 | pyyaml、matplotlib、pillow、fastapi、uvicorn、httpx、pytest |
| Unity | GitHub 主分支 | 固件主机单元测试 |
| ST 官方 HAL 与 CMSIS | GitHub 主分支 | 固件编译（首次运行自动克隆） |

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints \
    openjdk-21-jre-headless gcc gcc-arm-none-eabi libnewlib-arm-none-eabi git curl zip unzip python3-pip
pip install --break-system-packages pyyaml skidl cadquery matplotlib pillow fastapi uvicorn httpx pytest
```
也可以用 `server/Dockerfile`（未在本环境构建验证）。工具准备脚本会下载 Unity 和 Freerouting v2.1.0：`sh core/scripts/setup_tools.sh`。需要访问 GitHub。

## 2. 五分钟冒烟：跑通一个品类

```bash
python3 core/scripts/new_workspace.py ambient-lamp /tmp/ws      # 共享件 + 品类专属件合成工作区
cd /tmp/ws && sh scripts/setup_tools.sh && python3 scripts/run_all.py
```
预期：终端依次打印 10 个阶段，全部 PASS；`reports/run_all_report.md` 是报告；`pcb/poc_power/board/lit_fab.zip` 是可送厂的 Gerber 和钻孔；`pcb/poc_power/board_preview.png` 是板子预览。风扇与加湿器把品类名换成 `lit-fan`、`humidifier`。示例结果见 `docs/examples/`。

耗时（沙箱内）：风扇约 50 秒，氛围灯和加湿器各约 75 秒，其中自动布线占一半以上。

只跑部分阶段：`python3 scripts/run_all.py --only spec,pins`。注意有依赖：固件编译需要先有「参数换算」和「引脚」阶段生成的头文件，否则编译会因缺头文件失败。

## 3. 流水线做了什么

| 阶段 | 做什么 | 失败时 |
|---|---|---|
| spec | 共用检查（结构、需求、命名、引脚冲突、BOM、高风险特性须评审）加品类专属检查 | 报告「回流到」哪个环节 |
| timing | 把数据表参数换算成固件参数并校验（灯珠时序、水位传感阈值与响应时间） | 无可行解就失败 |
| pins | 校验 MCU 引脚是否存在、是否占用 SWD、复用功能或 ADC 通道是否有效，生成 `board_pins.h` | 引脚冲突、复用错误 |
| netlist | SKiDL 生成网表，做 ERC、封装焊盘与引脚核对、MCU 接线与 spec 交叉检查 | ERC 错误、焊盘对不上 |
| bom | 由网表生成 BOM，合并已核实的料号 | |
| board | 摆放、Freerouting 自动布线、铺地、DRC、导出 Gerber/钻孔/坐标/STEP | DRC 违规、有未连接项 |
| assembly | 用真实布板逐器件做结构干涉与净空检查 | 干涉、净空不足、缩进超限 |
| skeleton | 整机包络检查（仅风扇） | 超出包络 |
| fw-test | 主机单元测试（含共享按键模块） | 测试失败 |
| fw-build | 用 ST 官方 HAL 加 ARM 工具链独立编译，自有代码零警告 | 编译错误 |

阶段顺序由每个模板的 `pipeline.yaml` 决定，引擎是 `core/scripts/run_all.py`。

## 4. 三个品类各自验证了什么

| 品类 | 关键参数与检查 | 过程中被检查抓出的真实问题 |
|---|---|---|
| 桌面风扇 | 风扇与整机包络、电流与限流开关余量、堵转与过流保护 | 120 mm 风扇与 190 mm 高度冲突；USB-C 缩进超限；限流开关无电流模拟输出；按键高度放不进净空 |
| 氛围灯 | 电流预算与有效亮度、灯珠输入电平、灯珠时序、环形几何、混光高度 | 灯珠要求 3.5 V 高电平而 MCU 只有 3.3 V，必须电平转换；USB 开孔太窄；灯珠离开口边缘 0.4 mm；按键焊盘离板边不足 |
| 加湿器 | 交流水位检测、缺水响应不超过 5 秒、传感器阈值裕量、电极高于雾化片、水箱连续运行时长、水电分隔 | 水含电导率范围决定短路与有水能否区分；含水的产品必须标记安规评审 |

故障注入清单（改一处，预期看到对应的 FAIL），可用来验证你自己的环境：

| 模板 | 修改 | 预期 |
|---|---|---|
| lit-fan | `size_mm: 92` 改 `120` | 头部外径超过包络宽 |
| lit-fan | `current_max_a: 0.26` 改 `0.6` | 估算负载超过 USB 预算 |
| ambient-lamp | `count: 12` 改 `30` | 最大有效亮度低于目标 |
| ambient-lamp | `level_shifter: true` 改 `false` | 灯珠输入高电平高于 MCU 输出 |
| humidifier | `confirm_samples: 3` 改 `6` | 缺水响应超过 5000 ms |
| humidifier | `bipolar: true` 改 `false` | 直流检测会电解腐蚀电极 |
| humidifier | `safety_review_required: true` 改 `false` | 含高风险特性必须评审 |

固件测试的有效性靠变异测试验证：往核心代码里故意注入 bug，测试应当失败。风扇、氛围灯、加湿器、共享按键模块都做过，加湿器的 9 个注入全部被抓到。

## 5. 后端服务

```bash
PLATFORM_TOKEN=换成你的令牌 python3 -m uvicorn server.app:app --port 8000     # 管理界面在 /
python3 -m pytest server/tests -q                                                # 接口测试
python3 server/tests/e2e.py                                                      # 四个任务并行的端到端（需要全套工具）
```
接口列表、环境变量与安全限制见 `server/README.md`。要点：隔离靠目录不靠沙箱；对外开放前须放进容器并换成按用户的鉴权。

## 6. 验证矩阵

| 已验证（沙箱内） | 未验证 |
|---|---|
| 三个品类的完整流水线；服务接口与并行端到端；固件主机测试与变异测试；ST HAL 加 ARM 工具链独立编译；SKiDL ERC；自动布线加 DRC；结构装配检查 | PlatformIO 构建本身；任何实物行为（时钟、PWM、DMA 时序、ADC、看门狗、限流动作）；KiCad 原生 ERC（需 KiCad 8 以上）；CI 在真实 GitHub 上运行；Dockerfile 构建；布板的 EMC、热与信号完整性 |

占位或假设，须按数据表或实测核对：阻容与 TVS 数值；LDO、电平转换芯片的引脚与额定值；风扇与灯珠型号；雾化模块的外形与电流（商家页面标称值）；水的电阻范围；器件高度表；各档位占空比。

## 7. 常见问题与排错

| 现象 | 原因与做法 |
|---|---|
| Freerouting 报 `UnsupportedClassVersionError` | 用了 v2.5.0。改用 v2.1.0（`setup_tools.sh` 已处理） |
| 自动布线偶尔不达标 | Freerouting 有随机性。布板脚本最多重试 5 次；仍失败再单独重跑 |
| DRC 报铜到板边违规 | 已通过把布线边界内缩 0.55 mm 解决；若改了板形，确认板框是凸多边形 |
| 铺地时 Python 崩溃（Segmentation fault） | KiCad 7 的已知限制：程序新建的板子必须先保存再重新载入 |
| 导入布线结果失败 | KiCad 7 的 Python 接口不能对已载入的板子导入 SES，脚本已自写导入器 |
| 固件编译报找不到 `lamp_config.h` 或 `humi_config.h` | 没先跑「参数换算」阶段 |
| 并行任务第一次运行时报目录已存在 | 共享缓存已改为原子写入；若自己改了脚本，保持先克隆到临时目录再改名 |
| 沙箱重置后工具丢失 | 重新执行第 1 节的安装命令；仓库本身不受影响 |
| 固定位置的器件被拒绝 | 布板器检查固定器件的重叠与焊盘离板边不足 0.55 mm，按提示调整 spec 的 `pcb.layout` |

## 8. 新增品类

1. 复制 `templates/ambient-lamp/` 为起点。
2. 改 `spec/product.yaml`：板形、`pcb.layout`、`electrical.pins`、品类参数。
3. 写 `scripts/check_spec.py`：用 `Report` 做共用检查，再加品类专属检查。
4. 写网表生成器，输出 `pcb/poc_power/circuit.json`；写结构装配检查，读取 `pcb/poc_power/board_layout.json`。
5. 写固件：`fw/lib/lit_core/lit_core.{c,h}`、`fw/test/test_core/test_main.c`、`fw/src/`（文件名是共享脚本的约定）。
6. 写 `pipeline.yaml`；在 `server/app.py` 的 `TEMPLATES` 里登记。

## 9. 数据来源

| 内容 | 来源 |
|---|---|
| STM32C011F6 引脚、复用功能 | ST 数据表 DS13866 Rev 3、KiCad 官方符号、Zephyr hal_stm32 引脚文件（三方交叉）；ADC 通道取自 KiCad 官方符号 |
| TPS2051C、TPS2065C 限流开关 | TI 产品页与数据表摘要：使能高有效、固定限流、故障标志低有效开漏 |
| WS2812B 灯珠 | 多家数据表；不同版本的时序、复位时间与输入电平要求不同，故固件时序由 spec 参数换算 |
| 雾化模块 | 商家页面标称值（5 V、约 2 W、108–113 kHz），非数据表 |
| 参考风扇 | Noctua NF-A9 5V PWM 规格页，仅作参数依据 |

## 10. 限制与免责

自动布板、结构与固件检查的结果仅作工程参考。模具、PCB 投产、认证与电气安全必须由专业人员复核并做实物验证。加湿器含水与电共存，须由专业人员评审防水、绝缘、防干烧与电极材料，并经样品验证。成本、认证与合规不在自动化范围内。

## 11. 命令速查

```bash
python3 core/scripts/new_workspace.py <lit-fan|ambient-lamp|humidifier> /tmp/ws   # 合成工作区
cd /tmp/ws && python3 scripts/run_all.py                                          # 完整流水线
python3 scripts/check_spec.py --strict                                            # 只做 spec 检查
python3 scripts/gen_pins.py                                                       # 引脚校验并生成头文件
python3 -m pytest server/tests -q                                                 # 服务接口测试（在仓库根目录）
```
