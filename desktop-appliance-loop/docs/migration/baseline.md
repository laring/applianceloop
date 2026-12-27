# M0 迁移基线

平台 main ab6d85e7，gitlink modules/applianceloop 分离在 6de0e4a747e630357a243c77bb867cb785f63f51。子模块 docs 下两份未跟踪文档随备份保留。来源父仓库 main 9eb2faa4，来源目录未跟踪，以 84 文件 SHA-256 为准。目标子模块快照 220 文件，另存完整历史 bundle。source-diff.csv 按共享层和风扇路径归一后对比，哈希为原字节，行数忽略换行差异。file-map.csv 逐个记录来源去向。

两个独立副本 compileall 成功。目标 pytest 22 通过，风扇 spec、pins 严格门禁通过。来源 pytest 9 通过，氛围灯生成与严格检查通过。两次规格检查各有 1 条警告，未选阶段不计通过。

## 功能差异与决策

|阶段|来源新增或差异|目标已有能力与保留策略|
|---|---|---|
|M1|共享 Report、风险标记、ADC 通道、顶层 external_parts|保留包装、看门狗、机电包络、嵌套外购件和来源链接|
|M2|共享按键事件、交流电极检测、保护参数换算、风扇模板生成|保留根风扇、外贴检测与实测放行，独立标识 humidifier|
|M3|电极网表、圆板与湿干分区装配|沿用目标 KiCad 多解释器、工作区隔离、布线规则、DRC 与网罩|
|M4|humidifier API、生成头文件与端到端用例|沿用既有路由、鉴权、快照、约束、确认、产物归档|
|M5|品类路径、风险门禁、规格骨架|保留工程验证工作台、参数反馈和规格助手|
|M6|多品类验收|验证既有 IIINNOW 中继契约和旧数据隔离|

## 依赖差异

两侧 server/requirements.txt 内容一致，fastapi>=0.110、uvicorn>=0.29、pyyaml、pydantic>=2、httpx、pytest、skidl、cadquery、matplotlib、pillow。无新增运行时 Python 或 npm 依赖。共享固件新增 common/button.c、Unity 按键测试和 STM32C0 HAL ADC/ADCEx，保留 I2C/UART。两侧均用 Java 21、Freerouting、KiCad、gcc 和 arm-none-eabi-gcc。保留目标的工具缓存、工作区环境变量、Docker 与 Jenkins 配置；来源 CI、容器、示例报告不可替代实测。
