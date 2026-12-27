# 桌面小家电 · 垂直工程闭环（v0.1 试点）

## 工程工作台

参阅 [服务与接口](server/README.md) 和 [迁移验收报告](docs/migration/REPORT.md)。工作区生成器支持 lit-fan、ambient-lamp、desktop-humidifier（外贴液位）和 humidifier（交流电极）。产品规划可将规格骨架移交到通用项目。

## 一键运行整条流水线

```bash
sh scripts/setup_tools.sh        # 准备 Unity 与 Freerouting v2.1.0
python3 scripts/run_all.py       # 检查 → 引脚 → 网表 → BOM → 自动布板 → 结构装配 → 固件测试与编译
```

报告：`reports/run_all_report.md`；制造文件：`pcb/poc_power/board/lit_fab.zip`。
依赖：KiCad 7+（含 pcbnew）、Java 21、cadquery、skidl、arm-none-eabi-gcc。详见 `docs`：指南文档与 `pcb/DESIGN.md`。


把"产品概念 → 结构 → 电子 → 固件 → 包装 → 成本 → 合规"放进一个 Git 仓库，
以 `spec/product.yaml` 为唯一数据源，每次提交由 CI 自动检查并指出问题应回流到哪个阶段。

## 目录

```
spec/            产品定义文件 product.yaml、BOM bom.csv（唯一数据源）
id/              工业设计：草图、效果图、CMF（造型锁定后以 3D 模型渲染为准）
mech/            结构：CadQuery/FreeCAD 参数化脚本 → STEP → SolidWorks 精修
pcb/             电子：KiCad 工程、网表、Gerber、坐标文件
fw/              固件：PlatformIO 工程、单元测试
pack/            包装：刀版、文案（产品图从 3D 模型导出）
cost/            成本：从 bom.csv 自动汇总的报告
compliance/      合规：认证清单、物料筛查、文案预审记录
reports/         CI 与评审报告
scripts/         检查脚本
```

## 试点产品选择（按风险从低到高）

| 轮次 | 产品 | 要点 |
|---|---|---|
| 第一轮 | 桌面风扇 / 氛围灯 | 低压直流，无发热、无水，先把闭环跑通 |
| 第二轮 | 暖杯垫 | 增加发热与温控保护，需过温冗余设计 |
| 第三轮 | 小型加湿器 | 水电共存，防水、防干烧、绝缘要求高 |

试点阶段建议机内不含市电：用外置已认证的电源适配器或 USB-C 供电，
市电安规（如 GB 4706 系列、IEC 60335 系列）留到第二个产品再引入，由专业安规人员主导。

## 流程与门禁

| 阶段 | 产出 | 进入下一阶段的门禁 |
|---|---|---|
| 0 产品定义 | product.yaml v0、目标成本、目标市场 | 需求都有 ID 和验证方法 |
| 1 造型 | 效果图、外形包络、CMF | 包络尺寸写入 mech 并锁定 |
| 2a 结构 | 参数化 3D 模型 | 壁厚/拔模/干涉检查通过 |
| 2b 电子 | 原理图 → PCB | ERC、DRC 通过；封装与位号一一对应 |
| 2c 固件 | 工程骨架 | 编译与单元测试通过；引脚表一致 |
| 3 整机耦合 | PCB STEP + 外壳装配 | 无干涉、接口位置对齐 |
| 4 派生物 | 爆炸图、工程图、包装稿、BOM、成本表 | 全部由模型和 bom.csv 导出，不重画 |
| 5 评审 | 模具评审稿、认证清单 | 模具厂、认证机构复核 |

2a、2b、2c 在包络与引脚表锁定后可并行。

## 反馈回路规则

| 触发 | 回流 |
|---|---|
| PCB 放不进内腔 | 放大包络，或缩板、改层数、换小封装 |
| BOM 超目标成本 | 换器件、砍 should/could 需求 |
| 物料 RoHS 状态未知 | 向供应商取声明，或换料 |
| 引脚重复分配 | 回改原理图，同步固件 |
| 模具厂 DFM 意见 | 回改结构，必要时微调造型 |
| 目标市场变化 | 重算认证清单与 BOM |

## 使用

```bash
pip install pyyaml
python scripts/check_spec.py            # 查看问题与回流建议
python scripts/check_spec.py --strict   # 有 FAIL 时返回非 0（CI 用）
```

## 与你原有提示词的对应

每个提示词变成一个"阶段 Agent"，约定：

1. 输入只读 `spec/product.yaml`（及上游产出文件），不重新定义参数；
2. 产出写入自己的目录，并把需要共享的参数回写 product.yaml；
3. 无法确认的内容标 TBD / 待验证，不得编造；
4. 图纸、模型、包装图等派生物由模型和 BOM 导出，而不是重新生成图片。

## 免责

AI 输出仅作工程参考。模具、PCB 投产、认证与任何涉及电气安全的设计，
必须经专业人员复核并完成实物测试后方可量产。
