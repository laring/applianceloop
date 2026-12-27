# 垂直工程平台 · 后端服务

把流水线（`scripts/run_all.py`）包装成 HTTP 服务：每个产品一个独立工作区，spec 可在线修改，流水线异步运行并实时回传阶段状态，产物可下载。服务自带同源管理界面（`/`）。

## 启动
```bash
pip install -r server/requirements.txt          # 另需 KiCad、Java 21、arm-none-eabi-gcc（见 Dockerfile）
sh scripts/setup_tools.sh
PLATFORM_TOKEN=换成你的令牌 python3 -m uvicorn server.app:app --host 127.0.0.1 --port 8000
```
容器：`docker build -f server/Dockerfile -t vertical-platform .`。容器使用非 root 账户，推荐把端口映射限定到本机，并通过环境传入随机访问令牌。使用自备卷时，确保服务账户对 /data 有写权限。

## 环境变量
`PLATFORM_DATA` 数据目录｜`PLATFORM_TOKEN` 访问令牌（业务接口默认需要 `Authorization: Bearer`，`/api/health` 除外）｜`PLATFORM_WORKERS` 并发任务数（默认 2）｜`PLATFORM_RUN_TIMEOUT` 单任务超时（默认 1500 s）｜`PLATFORM_CORS` 允许的跨域来源

Windows 本机启动器设置 `APPLIANCE_LOCAL_WORKBENCH=1`，允许从 `127.0.0.1` 直接打开同源工作台，无需手动输入令牌。该模式仅用于可信的本机环境，本机程序也可以模拟浏览器请求。NAS、容器和反向代理部署请保持此选项关闭。

## 产品定义说明与 AI 优化

工作台在本机解析编辑中的 YAML。点击说明或本地检查结果可定位到原文。点击「生成建议」后，服务向本机 IIINNOW 工程网关（127.0.0.1 的 8765 端口）请求当前模型，仅提交优化目标和允许修改的字段。请先在 IIINNOW 设置中配置模型。不会提交整份 YAML 或确认记录。模型建议不代表测试结论。勾选应用后可撤销，点击「保存定义」才写入项目。

## API
| 方法与路径 | 作用 |
|---|---|
| `GET /api/health` | 服务与工具可用性（KiCad、Java、ARM 工具链、cadquery、skidl） |
| `GET /api/cases` | IIINNOW 案例列表及对应 YAML 规格 |
| `GET /api/templates` | 硬件模板包括 lit-fan、ambient-lamp、desktop-humidifier（外贴）和 humidifier（交流电极），blank 仅做规格检查 |
| `POST /api/products` | 创建产品 `{name, template, spec?}` |
| `GET/DELETE /api/products[/{id}]` | 列表、详情、删除 |
| `GET/PUT /api/products/{id}/spec` | 读取、保存 spec（保存时做 YAML 校验与通用检查） |
| `POST /api/products/{id}/runs` | 启动任务 `{stages?: [...]}`，返回 202；同一产品已有任务时返回 409 |
| `GET /api/runs/{rid}` | 任务状态、各阶段结果、日志尾部（轮询即可看到实时进度） |
| `GET /api/products/{id}/artifacts` | 产物列表 |
| `GET /api/products/{id}/files/{path}` | 下载产物（限工作区内、限类型） |
| `GET /api/products/{id}/report` | 最近一次流水线报告 |

可选阶段：`spec, timing, pins, netlist, bom, board, assembly, skeleton, fw-test, fw-build`（各品类按自己的 `pipeline.yaml` 清单运行其中一部分）；选择阶段时依赖会自动补全（如选 `assembly` 会带上 `netlist, board`）。

## 新增品类
工作区由「共享件 + 品类专属件」合成（`scripts/new_workspace.py`）：
- **共享件**（仓库根目录）：流水线引擎 `scripts/run_all.py`、MCU 引脚工具 `gen_pins.py`、BOM 同步、**spec 驱动的布板器** `pcb/build_board.py`、固件工具链与 MCU 引脚数据。
- **专属件**（`templates/<品类>/`）：产品定义 `spec/product.yaml`、阶段清单 `pipeline.yaml`、该品类的 spec 检查、网表生成器、结构装配检查、固件业务逻辑与硬件层。

新增一个品类的步骤：
1. 复制 `templates/ambient-lamp/` 作为起点，改 `spec/product.yaml`（板形、`pcb.layout`、引脚表等）。
2. 写网表生成器，输出 `pcb/poc_power/circuit.json`（共享布板器读取）；写结构装配检查，读取 `pcb/poc_power/board_layout.json`。
3. 写固件逻辑，目录与文件名沿用 `fw/lib/lit_core/lit_core.{c,h}` 与 `fw/test/test_core/test_main.c`（共享的编译与测试脚本依赖这些名字）。
4. 在 `pipeline.yaml` 里列出阶段；在 `server/app.py` 的 `TEMPLATES` 里登记。

已验证的两个品类：桌面风扇（梯形板、风扇调速、堵转与过流保护）与桌面氛围灯（圆形板、12 颗灯珠环形排布、电平转换、电流限幅、灯罩混光）。它们共用同一套引擎与布板器，因此这套结构对“换品类”是成立的。

已知的技术债：风扇的专属文件仍留在仓库根目录，与共享件混在一起，应迁入 `templates/lit-fan/`；两个品类的 spec 检查与固件核心各自独立，尚未抽取共同部分；做第三个品类时再评估是否抽取。

## 安全与限制（请先读）
- 任务只会运行模板里的固定脚本，不执行用户提交的代码；spec 用 `yaml.safe_load` 解析，下载做了路径与类型限制，有单任务超时。
- **隔离靠目录，不靠沙箱**：任务以服务进程的权限运行。对外开放或多租户使用前，应放进容器、限制资源与网络，并换成按用户的鉴权（现在只有一个共享令牌）。
- 单机线程池，没有任务队列持久化与水平扩展；服务重启会把进行中的任务标记为失败。
- 数据存放在文件系统（无数据库）。
- 已发布的网页版平台页面受浏览器安全策略限制，不能直接访问本服务；请使用本服务自带的界面，或把网页版部署到同源。
- 自动布板、结构与固件检查的结果仅作工程参考，须专业复核与实物验证。

严格流水线要求所有选中阶段及其依赖通过。必选阶段因缺工具被跳过时，任务状态为 failed，报告仍会列出原因。

### 规格修订和任务追溯

读取规格会返回 revision。保存规格时可附带读到的 revision，过期时返回 409。任务响应包含 spec_revision，可通过 GET /api/products/{id}/spec/versions/{revision} 获取对应 YAML。任务的 spec 阶段反馈包含问题、严重程度和回流目标。

## 产品规划与模板兼容

工作台顶栏的产品规划使用同源页面 /vertical-platform.html。规划在当前浏览器保存，可下载 YAML 或创建独立的 blank 工程。GET /api/cases 继续返回三个原有示例，GET /api/templates 还提供交流电极方案。该模板的 timing 依赖 spec，输出 fw/include/humi_config.h。旧外贴模板仍走 qualification 和实测确认。

完整联调使用 python server/tests/e2e.py。见 [迁移验收报告](../docs/migration/REPORT.md)。
