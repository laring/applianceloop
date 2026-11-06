# 垂直产品工程开发系统 V0.2

本地前后端 MVP，原工程完整保存在 desktop-appliance-loop/。Web 数据在 web/state.json 持久保存，首次启动读取提供的 product.yaml。

## 启动
已附带 PyYAML 纯 Python 模块及许可证，无需安装依赖。需要 Python 3.10+。在本目录执行：

    python -m pip install -r requirements.txt --target web/vendor --config-settings=--global-option=--without-libyaml
    python web/server.py

浏览器打开 http://127.0.0.1:8020 。仅监听本机，不需要账户；请勿直接暴露公网。

## 操作闭环
1. 产品定义中编辑 YAML 或 JSON，保存生成新修订。
2. 运行参数检查，查看门禁和自动创建的回流问题。
3. 把 PCB 长度改为 80，保存、检查，观察机电包络失败。
4. 改回 50，保存、重检，问题自动关闭。
5. 接口契约可确认当前版本；修改定义后需重新确认。

检查包括需求 ID、品牌一致性、PCB 平面包络、引脚冲突、BOM 已填成本。BOM 零报价会显示待验证。保存和检查使用版本冲突保护。历史定义、问题和检查记录保存在 state.json；应备份此文件。

## API
GET /api/state；POST /api/spec（source, revision）；POST /api/check（revision）；POST /api/issue（id,status,revision）；POST /api/contract（index,status,revision）。错误返回 400，版本冲突返回 409。

## 边界
这是本地工程管理 MVP。真实 KiCad ERC/DRC、CAD 干涉/DFM、固件编译测试均未接入，人工评审仍待完成，无量产放行能力。需求与接口参数通过产品定义编辑；工程资产仅展示真实存在文件及占位状态，尚无上传或 CAD 在线编辑。未提供生产多用户认证、数据库和 Git 自动提交。

未在压缩包中发现 Word 指南，本次依据所提供 YAML、设计任务书、BOM、脚本及原对话实现。源文件中的角色提示词只作为参考资料。


