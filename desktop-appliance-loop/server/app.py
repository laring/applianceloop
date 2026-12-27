#!/usr/bin/env python3
"""垂直工程平台后端（FastAPI）
- 产品工作区：由模板复制出独立目录，spec 可在线编辑
- 流水线任务：异步运行 scripts/run_all.py，实时回传各阶段状态；同一产品同时只允许一个任务
- 产物：报告、Gerber 压缩包、PCB、STEP 等，下载有路径与类型限制
环境变量: PLATFORM_DATA 数据目录；PLATFORM_TOKEN 访问令牌（业务 API 默认要求 Bearer）；
          APPLIANCE_LOCAL_WORKBENCH=1 允许本机回环地址的同源工作台免输令牌；
          PLATFORM_WORKERS 并发任务数（默认 2）；PLATFORM_RUN_TIMEOUT 单任务超时秒数（默认 1500）；
          PLATFORM_CORS 允许的跨域来源（逗号分隔，默认不开）
启动: python -m uvicorn server.app:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional

from .constraints import apply_changes, projection
from . import spec_assistant

import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

REPO = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("PLATFORM_DATA", REPO / "server" / "data")).resolve()
TOKEN = os.environ.get("PLATFORM_TOKEN", "")
RUN_TIMEOUT = int(os.environ.get("PLATFORM_RUN_TIMEOUT", "1500"))
MAX_SPEC = 200_000
for _s in ("products", "runs", "cache"):
    (DATA / _s).mkdir(parents=True, exist_ok=True)

from scripts.kicad_tools import has_pcbnew, kicad_bin
from scripts.humidifier_measurements import MEASUREMENTS, measurements_confirmed, parse_measurements

TEMPLATES = {
    "desktop-humidifier": {"name": "桌面加湿器（USB-C 5V、外贴液位检测）",
                           "runner": "run_all", "overlay": "desktop-humidifier",
                           "desc": "雾化电源与缺水保护、控制板、湿干分腔、固件及样机验证"},

    "lit-fan": {"name": "桌面风扇（低压直流，含 PCB 与固件）", "runner": "run_all",
                "desc": "完整自动化流水线：检查 → 引脚 → 网表 → BOM → 布板 → 结构装配 → 固件测试与编译"},
    "ambient-lamp": {"name": "桌面氛围灯（USB 5V、环形 LED，含 PCB 与固件）", "runner": "run_all", "overlay": "ambient-lamp",
                     "desc": "完整自动化流水线：spec 检查 → 灯珠时序与电流预算 → 引脚 → 网表 → BOM → 圆形板布板 → 灯罩结构装配 → 固件测试与编译"},
    "humidifier": {"name": "桌面加湿器（交流电极检测）", "runner": "run_all", "overlay": "humidifier",
                   "desc": "双向脉冲水位检测、缺水和传感器保护、圆形控制板与水隔板装配。需专业评审与样机验证。"},
    "blank": {"name": "空白产品（仅 spec 检查）", "runner": "generic",
              "desc": "只做 spec 结构与需求检查；其余阶段需要为该品类编写生成器后才能自动化"},
}
ALL_STAGES = ["spec", "timing", "pins", "netlist", "bom", "board", "assembly", "skeleton", "fan-guards", "fw-test", "fw-build", "qualification"]
DEPS = {"bom": ["netlist"], "board": ["netlist"], "assembly": ["netlist", "board"], "fw-test": ["timing"], "fw-build": ["pins", "timing"]}
STAGE_NAMES = {
    "tools": "外部工具准备", "spec": "产品定义检查", "timing": "灯珠时序与电流预算换算",
    "pins": "引脚校验与头文件生成", "netlist": "SKiDL 网表与 ERC", "bom": "BOM 同步",
    "board": "自动布板（摆放、布线、DRC、Gerber）", "assembly": "结构装配检查（真实布板）",
    "skeleton": "整机骨架包络检查", "fw-test": "固件主机单元测试", "fw-build": "固件 ARM 独立编译",
    "fan-guards": "Candidate A STEP", "qualification": "样机验证与放行条件",
}
GENERIC_NAMES = {
    "parse": "YAML 解析", "structure": "必需章节", "requirements": "需求清单",
    "locked": "锁定章节无 TBD", "safety": "安规评审标记", "questions": "待确认问题",
}
STAGE_ARTIFACTS = {
    "spec": ["fw/include/humidifier_config.h"],
    "timing": ["fw/include/lamp_config.h", "fw/include/humi_config.h"],
    "pins": ["fw/include/board_pins.h"],
    "netlist": ["pcb/poc_power/*.net", "pcb/poc_power/report.txt", "pcb/poc_power/circuit.json"],
    "bom": ["spec/bom.csv"],
    "board": ["pcb/poc_power/board_preview.png", "pcb/poc_power/board_report.txt",
              "pcb/poc_power/board/drc_report.txt", "pcb/poc_power/board/*.kicad_pcb",
              "pcb/poc_power/board/*.step", "pcb/poc_power/board/*.zip", "pcb/poc_power/board/*.kicad_pro"],
    "assembly": ["mech/*.png", "mech/*.step"],
    "fan-guards": ["mech/lit-a-*.step", "mech/lit-a-validation.json"],
    "skeleton": ["mech/*skeleton*.step"],
    "fw-build": [".tmp/fw_build-{id}/lit.elf"],
    "qualification": ["reports/humidifier_qualification.md"],
    "report": ["reports/run_all_report.md"],
}
ALLOWED_EXT = {".md", ".txt", ".png", ".zip", ".step", ".kicad_pcb", ".csv", ".yaml", ".h", ".json", ".net"}
PID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")

LOCAL_WORKBENCH = os.environ.get("APPLIANCE_LOCAL_WORKBENCH") == "1"
app = FastAPI(title="垂直工程平台", version="0.1")
if os.environ.get("PLATFORM_CORS"):
    app.add_middleware(CORSMiddleware, allow_origins=os.environ["PLATFORM_CORS"].split(","),
                       allow_methods=["*"], allow_headers=["*"])


if LOCAL_WORKBENCH:
    @app.middleware("http")
    async def protect_workbench_frames(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "frame-ancestors 'self' http://127.0.0.1:8020 http://localhost:8020"
        )
        return response


def local_workbench(request: Request):
    """Allow only the local UI on its own loopback origin, never a forwarded request."""
    server = request.scope.get("server")
    if not server or server[0] != "127.0.0.1" or not request.client or request.client.host != "127.0.0.1":
        return False
    host = request.headers.get("host")
    if host not in (f"127.0.0.1:{server[1]}", f"localhost:{server[1]}"):
        return False
    headers = request.headers
    if any(key == "forwarded" or key.startswith("x-forwarded-") for key in headers):
        return False
    origin = headers.get("origin")
    if (origin is not None or request.method not in ("GET", "HEAD")) and origin != f"http://{host}":
        return False
    return headers.get("sec-fetch-site") == "same-origin" and headers.get("x-appliance-workbench") == "1"


def auth(request: Request, authorization: str = Header(default="")):
    if LOCAL_WORKBENCH and not authorization and local_workbench(request):
        return
    if not TOKEN:
        raise HTTPException(503, "服务尚未配置访问令牌")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401, "需要有效的访问令牌")


def now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def pdir(pid: str) -> Path:
    if not PID_RE.match(pid) or not (DATA / "products" / pid).is_dir():
        raise HTTPException(404, "产品不存在")
    return DATA / "products" / pid


def meta_of(d: Path) -> dict:
    return json.loads((d / "meta.json").read_text(encoding="utf-8"))


# ---------------- spec 通用检查 ----------------
def generic_checks(spec_path: Path) -> list:
    out = []

    def add(name, title, status, summary):
        out.append({"name": name, "title": title, "status": status, "seconds": 0, "summary": summary})

    try:
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    except Exception as e:
        add("parse", "YAML 解析", "FAIL", str(e)[:120])
        return out
    if not isinstance(spec, dict):
        add("parse", "YAML 解析", "FAIL", "顶层必须是映射")
        return out
    add("parse", "YAML 解析", "PASS", "结构有效")
    miss = [k for k in ("meta", "requirements") if k not in spec]
    add("structure", "必需章节", "FAIL" if miss else "PASS", ("缺少: " + ", ".join(miss)) if miss else "meta、requirements 齐全")
    items = [i for i in ((spec.get("requirements") or {}).get("items") or []) if isinstance(i, dict)]
    ids = [i.get("id") for i in items]
    dup = sorted({x for x in ids if ids.count(x) > 1})
    tbd = [i.get("id") for i in items if str(i.get("verify", "TBD")).strip().upper() == "TBD"]
    add("requirements", "需求清单", "FAIL" if dup else ("WARN" if tbd or not items else "PASS"),
        f"{len(items)} 条；重复 ID {dup or '无'}；缺验证方法 {len(tbd)} 条")
    locked = [k for k, v in spec.items() if isinstance(v, dict) and v.get("status") == "locked"
              and "TBD" in json.dumps(v, ensure_ascii=False)]
    add("locked", "锁定章节无 TBD", "FAIL" if locked else "PASS", ("含 TBD: " + ", ".join(locked)) if locked else "通过")
    mains = bool(((spec.get("electrical") or {}).get("power") or {}).get("mains_in_device"))
    review = (spec.get("compliance") or {}).get("safety_review_required") is True
    hazards = (spec.get("meta") or {}).get("hazards") or []
    needs_review = mains or any(h in ("water", "heat", "battery", "mains") for h in hazards)
    add("safety", "安规评审标记", "FAIL" if needs_review and not review else "PASS",
        "风险特性未标记专业评审" if needs_review and not review else "通过")
    oq = [q for q in (spec.get("open_questions") or []) if isinstance(q, dict) and q.get("status") not in ("closed", "deferred")]
    add("questions", "待确认问题", "WARN" if oq else "PASS", f"{len(oq)} 个未关闭")
    return out


def validate_spec_text(text: str):
    if len(text.encode("utf-8")) > MAX_SPEC:
        raise HTTPException(413, "spec 过大")
    try:
        obj = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise HTTPException(400, f"YAML 无法解析: {str(e)[:160]}")
    if not isinstance(obj, dict):
        raise HTTPException(400, "spec 顶层必须是映射")


# ---------------- 工作区 ----------------
def make_workspace(tpl: str, dest: Path, name: str, spec_text: Optional[str]):
    t = TEMPLATES[tpl]
    dest.mkdir(parents=True)
    if t["runner"] == "run_all":
        from scripts.new_workspace import make
        make(t.get("overlay", tpl), dest)
    else:
        (dest / "spec").mkdir()
        (dest / "spec/product.yaml").write_text(yaml.safe_dump({
            "schema_version": 0.1, "project": {"focus": ["id", "mech"], "deferred": ["cost", "packaging", "compliance"]},
            "meta": {"product_name": name, "category": "TBD", "version": "v0.1"},
            "market": {"status": "draft", "target_regions": []},
            "requirements": {"status": "draft", "items": [{"id": "REQ-001", "text": "TBD", "priority": "must", "verify": "TBD", "owner": "system"}]},
            "open_questions": [{"id": "Q1", "status": "open", "text": "目标成本与价带"}],
            "compliance": {"status": "draft", "safety_review_required": False, "notes": "待核实"},
            "change_log": []}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if spec_text:
        (dest / "spec/product.yaml").write_text(spec_text, encoding="utf-8")


class CreateProduct(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    template: str = "blank"
    spec: Optional[str] = None


@app.get("/api/health")
def health():
    def mod(m):
        return subprocess.run([sys.executable, "-c", f"import {m}"], capture_output=True, cwd=str(DATA / "cache")).returncode == 0
    tools = {"kicad-cli": kicad_bin() is not None, "java": bool(shutil.which("java")),
             "arm-none-eabi-gcc": bool(shutil.which("arm-none-eabi-gcc")), "gcc": bool(shutil.which("gcc")),
             "pcbnew": has_pcbnew(), "cadquery": mod("cadquery"), "skidl": mod("skidl")}
    return {"ok": True, "time": now(), "auth": bool(TOKEN), "tools": tools}


@app.get("/api/cases", dependencies=[Depends(auth)])
def cases():
    examples = [
        ("lit-fan", "LIT 桌面风扇", "桌面风扇", "低压直流桌面风扇，含机械结构、PCB 与固件。"),
        ("ambient-lamp", "AURA 桌面氛围灯", "桌面氛围灯", "USB 5 V 供电的桌面氛围灯，含环形 LED、控制板与灯罩。"),
        ("desktop-humidifier", "桌面加湿器", "桌面加湿器", "USB-C 5 V 加湿器，含外贴液位检测、缺水保护和湿干分腔。"),
    ]
    entries = []
    for template, name, category, description in examples:
        overlay = TEMPLATES[template].get("overlay")
        source = f"templates/{overlay}/spec/product.yaml" if overlay else "spec/product.yaml"
        entries.append(dict(template=template, name=name, type=category, description=description,
                            source=source, spec=(REPO / source).read_text(encoding="utf-8")))
    return {"cases": entries}


@app.get("/api/templates", dependencies=[Depends(auth)])
def templates():
    return [{"id": k, "name": v["name"], "desc": v["desc"], "runner": v["runner"],
             "stages": stages_for(k)} for k, v in TEMPLATES.items()]


def stage_manifest(template, workspace=None):
    manifest = (workspace / "pipeline.yaml") if workspace else (
        REPO / "templates" / template / "pipeline.yaml")
    if manifest.is_file():
        return yaml.safe_load(manifest.read_text(encoding="utf-8"))["stages"]
    return [{"name": name} for name in STAGE_NAMES if name not in ("timing", "qualification")]


def stages_for(template, workspace=None):
    if TEMPLATES[template]["runner"] == "generic":
        return [{"name": k, "title": v} for k, v in GENERIC_NAMES.items()]
    return [{"name": row["name"], "title": row.get("title", STAGE_NAMES[row["name"]])}
            for row in stage_manifest(template, workspace)]


@app.post("/api/products", status_code=201, dependencies=[Depends(auth)])
def create_product(body: CreateProduct):
    if body.template not in TEMPLATES:
        raise HTTPException(400, "未知模板")
    if body.spec:
        validate_spec_text(body.spec)
    pid = (re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:20] or "p") + "-" + uuid.uuid4().hex[:6]
    d = DATA / "products" / pid
    try:
        make_workspace(body.template, d / "workspace", body.name, body.spec)
    except Exception as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(500, f"创建工作区失败: {e}")
    m = {"id": pid, "name": body.name, "template": body.template, "created": now()}
    (d / "meta.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    return m


def last_run(pid):
    rs = [r for r in list(RUNS.values()) if r["product"] == pid]
    return max(rs, key=lambda r: r["created"]) if rs else None


@app.get("/api/products", dependencies=[Depends(auth)])
def list_products():
    out = []
    for d in sorted((DATA / "products").iterdir()):
        if (d / "meta.json").exists():
            m = meta_of(d)
            lr = last_run(m["id"])
            out.append({**m, "last_run": {k: lr[k] for k in ("id", "status", "created")} if lr else None})
    return out


@app.get("/api/products/{pid}", dependencies=[Depends(auth)])
def get_product(pid: str):
    d = pdir(pid)
    meta = meta_of(d)
    return {**meta, "last_run": last_run(pid), "stages": stages_for(meta["template"], d / "workspace")}


@app.delete("/api/products/{pid}", dependencies=[Depends(auth)])
def delete_product(pid: str):
    with LOCK:
        d = pdir(pid)
        ensure_idle(pid, "有任务正在运行")
        shutil.rmtree(d)
    return {"deleted": pid}


def spec_path(product: Path) -> Path:
    return product / "workspace/spec/product.yaml"


def revision_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write_atomically(target: Path, content: bytes):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".write-", delete=False) as f:
            temporary = Path(f.name)
            f.write(content)
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def ensure_idle(pid: str, message: str):
    if any(r["product"] == pid and r["status"] in ("queued", "running") for r in RUNS.values()):
        raise HTTPException(409, message)


def record_spec_snapshot(product: Path, content: bytes) -> str:
    revision = revision_of(content)
    versions = product / "spec_versions"
    versions.mkdir(exist_ok=True)
    target = versions / f"{revision}.yaml"
    if not target.exists():
        write_atomically(target, content)
    return revision


@app.get("/api/products/{pid}/spec", dependencies=[Depends(auth)])
def get_spec(pid: str):
    with LOCK:
        content = spec_path(pdir(pid)).read_bytes()
    return {"spec": content.decode("utf-8"), "revision": revision_of(content)}


@app.get("/api/products/{pid}/spec/versions/{revision}", dependencies=[Depends(auth)])
def get_spec_version(pid: str, revision: str):
    if not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise HTTPException(404, "规格版本不存在")
    with LOCK:
        target = pdir(pid) / "spec_versions" / f"{revision}.yaml"
        if not target.is_file():
            raise HTTPException(404, "规格版本不存在")
        content = target.read_bytes()
    if revision_of(content) != revision:
        raise HTTPException(500, "规格快照校验失败")
    return {"spec": content.decode("utf-8"), "revision": revision}


class SpecBody(BaseModel):
    spec: str
    revision: Optional[str] = None


class OptimizationBody(SpecBody):
    goal: str = Field(default="", max_length=500)


@app.post("/api/products/{pid}/spec/explain", dependencies=[Depends(auth)])
def explain_spec(pid: str, body: SpecBody):
    pdir(pid)
    if len(body.spec.encode("utf-8")) > MAX_SPEC:
        raise HTTPException(413, "产品定义超过大小限制")
    return spec_assistant.inspect_draft(body.spec)[0]


@app.post("/api/products/{pid}/spec/optimize", dependencies=[Depends(auth)])
def optimize_spec(pid: str, body: OptimizationBody):
    pdir(pid)
    if not LOCAL_WORKBENCH:
        raise HTTPException(503, "此服务未启用本机 IIINNOW 模型连接。")
    if len(body.spec.encode("utf-8")) > MAX_SPEC:
        raise HTTPException(413, "产品定义超过大小限制")
    return spec_assistant.optimize(body.spec, body.goal.strip())


@app.put("/api/products/{pid}/spec", dependencies=[Depends(auth)])
def put_spec(pid: str, body: SpecBody):
    validate_spec_text(body.spec)
    content = body.spec.encode("utf-8")
    with LOCK:
        d = pdir(pid)
        ensure_idle(pid, "任务运行中，暂不能修改 spec")
        target = spec_path(d)
        previous = target.read_bytes()
        if body.revision is not None and body.revision != revision_of(previous):
            raise HTTPException(409, "规格已被修改，请重新加载后再保存")
        record_spec_snapshot(d, previous)
        revision = record_spec_snapshot(d, content)
        write_atomically(target, content)
        checks = generic_checks(target)
    return {"saved": True, "revision": revision, "checks": checks}



class ConstraintsBody(BaseModel):
    revision: str
    changes: dict


def constraint_view(content):
    source = content.decode("utf-8")
    spec = yaml.safe_load(source)
    pcb = spec.get("electrical", {}).get("pcb", {}) if isinstance(spec, dict) else {}
    size = pcb.get("size_mm", {})
    routing = pcb.get("routing_mm", {})
    diameter = pcb.get("diameter_mm") if pcb.get("shape") == "circle" else None
    return {**projection(source), "revision": revision_of(content), "pcb": {
        "width": diameter or size.get("l"), "depth": diameter or size.get("w"),
        "thickness": pcb.get("thickness_mm"), "diameter": diameter,
        "rules": {key: routing.get(key, default) for key, default in
                  {"track": 0.3, "clearance": 0.2, "via": 0.8, "drill": 0.4}.items()},
        "powerTrack": routing.get("power_track"),
    }}


@app.get("/api/products/{pid}/circuit/versions/{revision}", dependencies=[Depends(auth)])
def circuit_version(pid: str, revision: str):
    with LOCK:
        directory = pdir(pid)
        ensure_idle(pid, "检查任务正在运行")
        candidates = [run for run in list(RUNS.values()) if run["product"] == pid and
                      any(stage["name"] == "netlist" and stage["status"] != "SKIP"
                          for stage in run.get("stages", []))]
        latest = max(candidates, key=lambda run: (run.get("started", ""), run["created"]), default=None)
        if latest and latest.get("spec_revision") == revision and any(
            stage["name"] == "netlist" and stage["status"] == "PASS" for stage in latest["stages"]
        ):
            path = directory / "workspace/pcb/poc_power/circuit.json"
            if path.is_file():
                return {"revision": revision, "runId": latest["id"],
                        "circuit": json.loads(path.read_text(encoding="utf-8"))}
    raise HTTPException(404, "此规格版本没有可读取的网表结果，请运行 PCB 阶段检查。")


@app.get("/api/products/{pid}/constraints", dependencies=[Depends(auth)])
def get_constraints(pid: str):
    with LOCK:
        content = spec_path(pdir(pid)).read_bytes()
    return constraint_view(content)


@app.get("/api/products/{pid}/constraints/versions/{revision}", dependencies=[Depends(auth)])
def get_constraints_version(pid: str, revision: str):
    version = get_spec_version(pid, revision)
    return constraint_view(version["spec"].encode("utf-8"))

@app.put("/api/products/{pid}/constraints", dependencies=[Depends(auth)])
def put_constraints(pid: str, body: ConstraintsBody):
    if not body.changes or len(body.changes) > 150:
        raise HTTPException(422, {"code": "CONSTRAINT_INPUT"})
    with LOCK:
        workspace = pdir(pid)
        ensure_idle(pid, "任务运行中，暂不能修改 spec")
        target = spec_path(workspace)
        old = target.read_bytes()
        if body.revision != revision_of(old):
            raise HTTPException(409, {"code": "REVISION_CONFLICT"})
        try:
            text = apply_changes(old.decode("utf-8"), body.changes)
        except (ValueError, yaml.YAMLError):
            raise HTTPException(422, {"code": "CONSTRAINT_INPUT"})
        validate_spec_text(text)
        content = text.encode("utf-8")
        record_spec_snapshot(workspace, old)
        record_spec_snapshot(workspace, content)
        write_atomically(target, content)
    return constraint_view(content)


FAN_QUESTIONS = [
    ["model", "实际风扇型号", "Noctua NF-A9 5V PWM"],
    ["size", "外形尺寸", "92 × 92 × 25 mm"],
    ["power", "额定电压与最大电流", "5 V / 0.26 A"],
    ["pwm", "PWM 频率与极性", "25 kHz（21–28 kHz），有效高"],
    ["tach", "测速输出与脉冲数", "开集电极，2 脉冲/转"],
    ["pins", "接头与针序", "4 针：GND、+5 V、TACH、PWM"],
    ["source", "所选型号的数据表或规格页", "https://www.noctua.at/en/products/nf-a9-5v-pwm/specifications"],
    ["pwm_test", "PWM 电平及极性实测", ""],
    ["startup_test", "低档 40% 占空比起转实测", ""],
]
HUMIDIFIER_QUESTIONS = {
    "QH01": [["power_test", "稳态电流与测量工况", ""],
             ["cc_test", "两种插头方向及降档断电", ""], ["source", "波形或报告编号", ""]],
    "QH02": [["disconnect_test", "挂水、取箱、断线、浮子和干棉芯测试", ""],
             ["source", "标定记录或报告编号", ""]],
    "QH03": [["leak_test", "溢水、倾倒、冷凝和拆装检查", ""],
             ["guard_test", "干腔及高频驱动端防触及结果", ""], ["source", "试验报告编号", ""]],
    "QH04": [["result", "配件线序、雾量、温升、噪声和合规评审结论", ""],
             ["source", "试验报告和评审记录", ""]],
}


def spec_revision(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


QUESTION_STAGES = {
    "lit-fan": {"Q21": ["03", "06", "07", "11"]},
    "desktop-humidifier": {
        "QH01": ["03", "06", "11"],
        "QH02": ["03", "06", "07", "11"],
        "QH03": ["04", "08", "11"],
        "QH04": ["03", "06", "08", "10", "11"],
    },
}


def review_items(source, template):
    spec = yaml.safe_load(source)
    questions = spec.get("open_questions") if isinstance(spec, dict) else []
    items = []
    for question in questions if isinstance(questions, list) else ():
        if not isinstance(question, dict) or not isinstance(question.get("id"), str):
            continue
        qid = question["id"]
        measured = template == "desktop-humidifier" and qid in MEASUREMENTS
        closed = question.get("status") == "closed"
        confirmation = question.get("confirmation")
        if measured:
            closed = measurements_confirmed(spec, question)
        elif question.get("status") == "deferred" or (closed and not isinstance(confirmation, dict)):
            continue
        fan_review = template == "lit-fan" and qid == "Q21"
        fields = [["result", "核对结果", ""], ["source", "依据或实测记录", ""]]
        if fan_review:
            fields = FAN_QUESTIONS
        elif template == "desktop-humidifier":
            fields = HUMIDIFIER_QUESTIONS.get(qid, fields)
        fields = [{"key": key, "label": label, "reference": reference} for key, label, reference in fields]
        history = []
        if measured:
            fields = [{"key": key, "label": label, "reference": "", "number": "1" if integer else "any"}
                      for key, (label, integer) in MEASUREMENTS[qid][1].items()] + fields
            saved_history = question.get("confirmation_history")
            if isinstance(saved_history, list):
                history = [review for review in saved_history if isinstance(review, dict)]
            if not closed and isinstance(confirmation, dict):
                history.append(confirmation)
        items.append({
            "id": qid, "text": question.get("text", ""), "recommend": question.get("recommend", ""),
            "fields": fields, "measurement": measured, "history": history,
            "stages": QUESTION_STAGES.get(template, {}).get(qid, ["03"]),
            "candidate": "Noctua NF-A9 5V PWM" if fan_review else None,
            "confirmation": confirmation if closed else None,
        })
    return items


def review_records(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


@app.get("/api/products/{pid}/questions", dependencies=[Depends(auth)])
def list_questions(pid: str):
    d = pdir(pid)
    source = (d / "workspace/spec/product.yaml").read_text(encoding="utf-8")
    revision = spec_revision(source)
    saved = review_records(d / "question-records.json")
    return [
        {**item, "values": item["confirmation"].get("values", {}) if item["confirmation"] else saved.get(item["id"], {}),
         "revision": revision}
        for item in review_items(source, meta_of(d)["template"])
    ]


class QuestionRecord(BaseModel):
    values: dict[str, str]


def open_question(source, template, qid):
    item = next((item for item in review_items(source, template) if item["id"] == qid), None)
    if item is None:
        raise HTTPException(404, "此项目没有这个待确认项")
    if item["confirmation"] is not None:
        raise HTTPException(409, "此项已经确认")
    return item


def question_values(item, values):
    allowed = {field["key"] for field in item["fields"]}
    if set(values) - allowed or any(len(value) > 2000 for value in values.values()):
        raise HTTPException(400, "记录包含无效字段或超过输入长度")
    return {key: value.strip() for key, value in values.items() if value.strip()}


@app.put("/api/products/{pid}/questions/{qid}", dependencies=[Depends(auth)])
def save_question_record(pid: str, qid: str, body: QuestionRecord):
    d = pdir(pid)
    path = d / "question-records.json"
    with LOCK:
        source = (d / "workspace/spec/product.yaml").read_text(encoding="utf-8")
        item = open_question(source, meta_of(d)["template"], qid)
        values = question_values(item, body.values)
        records = review_records(path)
        if values:
            records[qid] = values
        else:
            records.pop(qid, None)
        write_atomically(path, json.dumps(records, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"values": values}


def yaml_child(parent, key):
    if isinstance(parent, yaml.MappingNode):
        return next((value for name, value in parent.value
                     if isinstance(name, yaml.ScalarNode) and name.value == key), None)
    return None


def mapping_edits(source, node, updates):
    """Return edits to these fields without reformatting the rest of the spec."""
    if not isinstance(node, yaml.MappingNode):
        raise HTTPException(409, "产品定义缺少所需的映射，请检查定义")
    edits = []
    additions = []
    for key, value in updates.items():
        encoded = json.dumps(value, ensure_ascii=False)
        current = yaml_child(node, key)
        if current is None:
            additions.append(f"{key}: {encoded}")
        else:
            start = current.start_mark.index
            end = start + len(source[start:current.end_mark.index].rstrip())
            edits.append((start, end, encoded))
    if additions:
        if node.flow_style:
            end = node.end_mark.index - 1
            separator = ", " if node.value and not source[:end].rstrip().endswith(",") else " "
            edits.append((end, end, separator + ", ".join(additions)))
        else:
            start = node.start_mark.index
            indent = " " * node.start_mark.column
            edits.append((start, start, ("\n" + indent).join(additions) + "\n" + indent))
    return edits


class QuestionConfirmation(QuestionRecord):
    confirmed_by: str = Field(max_length=80)
    verified: bool
    revision: str


@app.post("/api/products/{pid}/questions/{qid}/confirm", dependencies=[Depends(auth)])
def confirm_question(pid: str, qid: str, body: QuestionConfirmation):
    d = pdir(pid)
    path = d / "workspace/spec/product.yaml"
    template = meta_of(d)["template"]
    with LOCK:
        ensure_idle(pid, "Active pipeline run")
        source = path.read_text(encoding="utf-8")
        if body.revision != spec_revision(source):
            raise HTTPException(409, "产品定义已更新，请刷新后再确认")
        item = open_question(source, template, qid)
        values = question_values(item, body.values)
        pending = {"", "待测", "待实测", "待填写", "待确认", "未测", "tbd"}
        missing = [f["label"] for f in item["fields"] if values.get(f["key"], "").casefold() in pending]
        if missing:
            raise HTTPException(400, "请先填写 " + "、".join(missing))
        by = body.confirmed_by.strip()
        if not by or not body.verified:
            raise HTTPException(400, "请填写确认人并勾选核对声明")

        confirmation = {"by": by, "at": now(), "values": values}
        definition_updates = None
        if item["measurement"]:
            try:
                electrical = yaml.safe_load(source)["electrical"]
                definition_updates = parse_measurements(electrical, qid, values)
                if qid == "QH02":
                    confirmation["capdac_steps"] = electrical["level"]["capdac_steps"]
            except (KeyError, TypeError, ValueError) as error:
                raise HTTPException(400, str(error)) from error
        document = yaml.compose(source, Loader=yaml.SafeLoader)
        questions = yaml_child(document, "open_questions")
        matches = [node for node in questions.value if getattr(yaml_child(node, "id"), "value", None) == qid]
        if len(matches) != 1:
            raise HTTPException(409, "待确认项 ID 重复，请检查产品定义")
        review_updates = {"status": "closed", "confirmation": confirmation}
        if item["history"]:
            review_updates["confirmation_history"] = item["history"]
        edits = mapping_edits(source, matches[0], review_updates)
        if definition_updates is not None:
            section = yaml_child(yaml_child(document, "electrical"), MEASUREMENTS[qid][0])
            edits.extend(mapping_edits(source, section, definition_updates))
        if item["candidate"]:
            fan = yaml_child(yaml_child(yaml_child(document, "electrical"), "load"), "fan")
            edits.extend(mapping_edits(source, fan, {"model": values["model"]}))
        for start, end, value in sorted(edits, reverse=True):
            source = source[:start] + value + source[end:]
        validate_spec_text(source)
        record_spec_snapshot(pdir(pid), path.read_bytes())
        record_spec_snapshot(pdir(pid), source.encode("utf-8"))
        write_atomically(path, source.encode("utf-8"))
    return {"item": {**item, "confirmation": confirmation, "values": values, "revision": spec_revision(source)},
            "spec": source}



# ---------------- 流水线任务 ----------------
RUNS: dict = {}
LOCK = threading.Lock()
EXEC = ThreadPoolExecutor(max_workers=int(os.environ.get("PLATFORM_WORKERS", "2")))


def persist(run):
    write_atomically(DATA / "runs" / f"{run['id']}.json", json.dumps(run, ensure_ascii=False).encode("utf-8"))


for _f in (DATA / "runs").glob("*.json"):
    try:
        _r = json.loads(_f.read_text(encoding="utf-8"))
        if _r["status"] in ("queued", "running"):
            _r.update(status="failed", error="服务重启，任务中断")
        RUNS[_r["id"]] = _r
    except Exception:
        pass


def expand(only, dependencies=DEPS):
    need = set()
    pending = list(only)
    while pending:
        stage = pending.pop()
        if stage not in need:
            need.add(stage)
            pending.extend(dependencies.get(stage, ()))
    return [s for s in ALL_STAGES if s in need]


def archive_stage(run, ws, name, started_ns):
    saved = []
    for pattern in STAGE_ARTIFACTS.get(name, ()):
        for source in sorted(ws.glob(pattern.format(id=run["id"]))):
            if not source.is_file() or ws not in source.resolve().parents:
                continue
            stat = source.stat()
            if stat.st_mtime_ns < started_ns:
                continue
            relative = source.relative_to(ws)
            target = DATA / "runs" / run["id"] / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            saved.append({"path": relative.as_posix(), "size": stat.st_size, "stage": name})
    run["artifacts"] = run["artifacts"] + saved


def run_pipeline(run, ws: Path, template: str):
    tmp = ws / ".tmp"
    tmp.mkdir(exist_ok=True)
    tool_vars = {"PATH", "HOME", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
                 "TEMP", "TMP", "TMPDIR", "LANG", "JAVA_HOME", "VIRTUAL_ENV", "PYTHONPATH",
                 "FREEROUTING_JAR", "UNITY_DIR", "ST_DIR"}
    env = {key: value for key, value in os.environ.items()
           if key.upper() in tool_vars or key.startswith(("KICAD", "LC_"))}
    env.setdefault("ST_DIR", str(DATA / "cache" / "st"))
    env.update(RUN_TMP=str(tmp), OUT_DIR=(tmp / ("fw_build-" + run["id"])).as_posix(),
               RUN_EVENTS="1", PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    if os.name == "nt":
        # SKiDL resolves source paths relative to the project drive.
        env.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    cmd = [sys.executable, str(REPO / "scripts/run_all.py"), "--require-pass", "--workspace", str(ws)]
    if run["only"]:
        cmd += ["--only", ",".join(run["only"])]
    report = ws / "reports/run_all_status.json"
    previous = report.stat().st_mtime_ns if report.exists() else None
    posix = os.name == "posix"
    started_ns = time.time_ns()
    proc = subprocess.Popen(cmd, cwd=ws, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace", bufsize=1, start_new_session=posix)

    def stop():
        try:
            if posix:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except ProcessLookupError:
            pass

    timer = threading.Timer(RUN_TIMEOUT, stop)
    timer.start()
    try:
        for line in proc.stdout:
            if line.startswith("@@STAGE "):
                event = json.loads(line.removeprefix("@@STAGE "))
                run["stages"] = [s for s in run["stages"] if s["name"] != event["name"]] + [event]
                if event["status"] != "RUNNING":
                    archive_stage(run, ws, event["name"], started_ns)
                    persist(run)
            else:
                run["log"] = (run["log"] + [line.rstrip()])[-80:]
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            stop()
            proc.wait()
    archive_stage(run, ws, "report", started_ns)
    final = json.loads(report.read_text(encoding="utf-8")) if report.exists() and report.stat().st_mtime_ns != previous else []
    if final:
        logs = {s["name"]: s.get("log", "") for s in run["stages"]}
        run["stages"] = [dict(row, log=logs.get(row["name"], "")) for row in final]
    return proc.returncode == 0


def archive_firmware(run, workspace: Path):
    statuses = {stage["name"]: stage["status"] for stage in run["stages"]}
    if statuses.get("fw-test") != "PASS" or statuses.get("fw-build") != "PASS":
        return
    output = workspace / ".tmp" / ("fw_build-" + run["id"])
    firmware = output / "lit.elf"
    if not firmware.is_file() or firmware.stat().st_size == 0:
        raise RuntimeError("固件编译未生成可归档的 ELF")
    target = DATA / "runs" / f"{run['id']}.firmware.zip"
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        pending = Path(directory) / target.name
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(firmware, firmware.name)
            for file in (output / "lit.map", workspace / "fw/include/board_pins.h",
                         workspace / "fw/include/lamp_config.h", workspace / "fw/include/humi_config.h",
                         workspace / "fw/include/humidifier_config.h"):
                if file.is_file():
                    archive.write(file, file.name)
            archive.write(workspace / "spec/product.yaml", "product.yaml")
            manifest = {key: run[key] for key in ("id", "product", "spec_revision", "stages")}
            archive.writestr("checks.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        pending.replace(target)
    run["firmware"] = {"name": f"firmware-{run['id']}.zip", "size": target.stat().st_size}


def archive_pcb(run, workspace: Path):
    statuses = {stage["name"]: stage["status"] for stage in run["stages"]}
    if statuses.get("board") != "PASS" or statuses.get("netlist") != "PASS":
        return
    root = workspace / "pcb/poc_power"
    boards = sorted((root / "board").glob("*.kicad_pcb"))
    fabrication = sorted((root / "board").glob("*_fab.zip"))
    if len(boards) != 1 or len(fabrication) != 1:
        raise RuntimeError("PCB 检查通过，但缺少唯一的 KiCad 板文件和制造输出")
    required = [boards[0], fabrication[0], root / "board/drc_report.txt",
                root / "board_report.txt", workspace / "spec/product.yaml"]
    if any(not file.is_file() or not file.stat().st_size for file in required):
        raise RuntimeError("PCB 工程包缺少必需文件")
    target = DATA / "runs" / f"{run['id']}.pcb.zip"
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        pending = Path(directory) / target.name
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in required:
                archive.write(file, file.relative_to(workspace).as_posix())
            for file in sorted(root.glob("*.net")):
                archive.write(file, file.relative_to(workspace).as_posix())
            archive.writestr("checks.json", json.dumps({
                key: run[key] for key in ("id", "product", "spec_revision", "stages")
            }, ensure_ascii=False, indent=2))
        pending.replace(target)
    with target.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    run["pcb"] = {"name": f"PCB-{run['id']}.zip", "size": target.stat().st_size, "sha256": checksum}


def archive_pcb_bom(run, workspace):
    statuses = {stage["name"]: stage["status"] for stage in run["stages"]}
    if any(statuses.get(key) != "PASS" for key in ("netlist", "board", "bom")):
        return
    source = workspace / "spec/bom.csv"
    content = source.read_bytes()
    if not content.strip():
        raise RuntimeError("BOM 同步未生成有效的物料清单")
    target = DATA / "runs" / f"{run['id']}.bom.csv"
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        pending = Path(directory) / target.name
        pending.write_bytes(content)
        pending.replace(target)
    run["bom"] = {"name": f"PCB-BOM-{run['id']}.csv", "size": len(content),
                  "sha256": hashlib.sha256(content).hexdigest()}


def execute(rid):
    run = RUNS[rid]
    d = DATA / "products" / run["product"]
    run.update(status="running", started=now())
    persist(run)
    try:
        if revision_of(spec_path(d).read_bytes()) != run["spec_revision"]:
            raise RuntimeError("任务排队后工作区规格发生变化，请重新提交")
        tpl = TEMPLATES[meta_of(d)["template"]]
        if tpl["runner"] == "generic":
            run["stages"] = generic_checks(d / "workspace/spec/product.yaml")
            ok = all(s["status"] != "FAIL" for s in run["stages"])
        else:
            ok = run_pipeline(run, d / "workspace", meta_of(d)["template"])
        if revision_of(spec_path(d).read_bytes()) != run["spec_revision"]:
            raise RuntimeError("任务运行期间规格发生变化，请重新提交")
        if ok:
            archive_firmware(run, d / "workspace")
            archive_pcb(run, d / "workspace")
            archive_pcb_bom(run, d / "workspace")
        run["status"] = "done" if ok else "failed"
    except Exception as e:
        run.update(status="failed", error=str(e)[:300])
    run["finished"] = now()
    persist(run)


class RunBody(BaseModel):
    stages: list[str] = []
    revision: Optional[str] = None


@app.post("/api/products/{pid}/runs", status_code=202, dependencies=[Depends(auth)])
def start_run(pid: str, body: RunBody = RunBody()):
    with LOCK:
        workspace = pdir(pid)
        template = meta_of(workspace)["template"]
        stages = stage_manifest(template, workspace / "workspace") if template != "blank" else []
        available = {row["name"] for row in stages} - {"tools"}
        dependencies = {row["name"]: row.get("depends", DEPS.get(row["name"], [])) for row in stages}
        bad = [stage for stage in body.stages if stage not in available]
        if bad:
            raise HTTPException(400, f"未知阶段: {bad}")
        ensure_idle(pid, "该产品已有任务在运行")
        content = spec_path(workspace).read_bytes()
        if body.revision is not None and body.revision != revision_of(content):
            raise HTTPException(409, {"code": "REVISION_CONFLICT"})
        revision = record_spec_snapshot(workspace, content)
        run = {"id": uuid.uuid4().hex[:10], "product": pid, "status": "queued", "created": now(),
               "spec_revision": revision, "only": [stage for stage in expand(body.stages, dependencies) if stage in available],
               "stages": [], "log": [], "artifacts": []}
        persist(run)
        RUNS[run["id"]] = run
        response = dict(run)
    EXEC.submit(execute, run["id"])
    return response


@app.get("/api/runs/{rid}", dependencies=[Depends(auth)])
def get_run(rid: str):
    if rid not in RUNS:
        raise HTTPException(404, "任务不存在")
    return RUNS[rid]


@app.get("/api/runs/{rid}/firmware", dependencies=[Depends(auth)])
def get_firmware(rid: str):
    run = get_run(rid)
    if run["status"] != "done" or not run.get("firmware"):
        raise HTTPException(404, "没有已通过检查的固件交付包")
    file = DATA / "runs" / f"{rid}.firmware.zip"
    if not file.is_file():
        raise HTTPException(404, "固件交付包不存在")
    return {"base64": base64.b64encode(file.read_bytes()).decode("ascii")}


@app.get("/api/runs/{rid}/pcb", dependencies=[Depends(auth)])
def get_pcb_package(rid: str):
    run = get_run(rid)
    if run["status"] != "done" or not run.get("pcb"):
        raise HTTPException(404, "没有已通过检查的 PCB 工程包")
    file = DATA / "runs" / f"{rid}.pcb.zip"
    if not file.is_file():
        raise HTTPException(404, "PCB 工程包不存在")
    content = file.read_bytes()
    if len(content) != run["pcb"]["size"] or hashlib.sha256(content).hexdigest() != run["pcb"]["sha256"]:
        raise HTTPException(409, "PCB 工程包校验失败")
    return {"base64": base64.b64encode(content).decode("ascii")}


@app.get("/api/runs/{rid}/bom", dependencies=[Depends(auth)])
def get_pcb_bom(rid: str):
    run = get_run(rid)
    metadata = run.get("bom")
    file = DATA / "runs" / f"{rid}.bom.csv"
    if run["status"] != "done" or not metadata or not file.is_file():
        raise HTTPException(404, "没有已归档的 PCB BOM")
    content = file.read_bytes()
    if len(content) != metadata["size"] or hashlib.sha256(content).hexdigest() != metadata["sha256"]:
        raise HTTPException(409, "PCB BOM 校验失败")
    return {"base64": base64.b64encode(content).decode("ascii")}


@app.get("/api/products/{pid}/runs", dependencies=[Depends(auth)])
def list_runs(pid: str):
    pdir(pid)
    rows = []
    for run in list(RUNS.values()):
        if run["product"] == pid:
            row = {k: run[k] for k in ("id", "status", "created", "finished") if k in run}
            row["attention"] = any(s["status"] in ("SKIP", "WARN") for s in run["stages"])
            rows.append(row)
    return sorted(rows, key=lambda r: r["created"], reverse=True)


@app.get("/api/runs/{rid}/files/{path:path}", dependencies=[Depends(auth)])
def get_run_file(rid: str, path: str):
    run = get_run(rid)
    if not any(f["path"] == path for f in run.get("artifacts", [])):
        raise HTTPException(404, "本次任务没有该产物")
    root = (DATA / "runs" / rid).resolve()
    file = (root / path).resolve()
    if root not in file.parents or not file.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(file, filename=file.name)


APPEARANCE_FILES = (
    "geometry.json", "front-rim.svg", "rear-rim.svg",
    "front-guard-drawing.svg", "rear-guard-drawing.svg",
    "front-view.svg", "side-view.svg", "cad-preview.svg",
    "lit-a-front-guard.step", "lit-a-rear-guard.step", "lit-a-guards-assembly.step",
    "lit-a-validation.json",
)


def appearance_product(pid: str) -> Path:
    product = pdir(pid)
    if meta_of(product)["template"] != "lit-fan":
        raise HTTPException(404, "此产品没有候选 A 网罩生成器")
    return product


def appearance_manifest(product: Path):
    path = product / "appearance" / "latest.json"
    if not path.is_file():
        return None
    manifest = json.loads(path.read_text(encoding="utf-8"))
    return {**manifest, "current": revision_of(spec_path(product).read_bytes()) == manifest["spec_revision"]}


@app.get("/api/products/{pid}/appearance", dependencies=[Depends(auth)])
def get_appearance(pid: str):
    return {"appearance": appearance_manifest(appearance_product(pid))}


@app.post("/api/products/{pid}/appearance", dependencies=[Depends(auth)])
def generate_appearance(pid: str):
    product = appearance_product(pid)
    source = spec_path(product).read_bytes()
    spec_revision = revision_of(source)
    directory = product / "appearance"
    directory.mkdir(exist_ok=True)
    build_id = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staging = Path(tmp) / "build"
        staging.mkdir()
        spec = Path(tmp) / "product.yaml"
        spec.write_bytes(source)
        try:
            result = subprocess.run(
                [sys.executable, str(REPO / "mech/build_fan_guards.py"), str(spec), str(staging), "--appearance"],
                capture_output=True, timeout=90,
            )
        except subprocess.TimeoutExpired as error:
            raise HTTPException(422, "网罩几何生成超时") from error
        if result.returncode:
            raise HTTPException(422, "网罩几何未通过生成或校验")
        with zipfile.ZipFile(staging / "candidate-a.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for name in APPEARANCE_FILES:
                archive.write(staging / name, name)
        publish = {
            "id": build_id, "spec_revision": spec_revision, "geometry": json.loads(
                (staging / "geometry.json").read_text(encoding="utf-8")),
        }
        with LOCK:
            if revision_of(spec_path(product).read_bytes()) != spec_revision:
                raise HTTPException(409, {"code": "REVISION_CONFLICT"})
            staging.rename(directory / build_id)
            write_atomically(directory / "latest.json", json.dumps(publish).encode("utf-8"))
    return {"appearance": {**publish, "current": True}}


@app.get("/api/products/{pid}/appearance/{build_id}/{name}", dependencies=[Depends(auth)])
def get_appearance_file(pid: str, build_id: str, name: str):
    product = appearance_product(pid)
    if not re.fullmatch(r"[a-f0-9]{32}", build_id) or name not in (*APPEARANCE_FILES, "candidate-a.zip"):
        raise HTTPException(404, "交付物不存在")
    path = product / "appearance" / build_id / name
    if not path.is_file():
        raise HTTPException(404, "交付物不存在")
    return {"name": name, "base64": base64.b64encode(path.read_bytes()).decode("ascii")}


# ---------------- 固件源码 ----------------
FIRMWARE_SOURCE_EXT = {".c", ".h", ".cpp", ".hpp", ".s", ".ld", ".ini", ".sh", ".yaml", ".md"}
FIRMWARE_SOURCE_MAX = 256 * 1024


def firmware_sources(pid):
    product = pdir(pid).resolve()
    root = product / "workspace/fw"
    if root.resolve() != root:
        raise HTTPException(404, "固件源码目录不可用")
    files = {}
    for file in sorted(root.rglob("*")):
        relative = file.relative_to(root)
        if not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part) for part in relative.parts):
            continue
        if (file.suffix.lower() in FIRMWARE_SOURCE_EXT and file.resolve() == file
                and file.is_file() and file.stat().st_size <= FIRMWARE_SOURCE_MAX):
            files[relative.as_posix()] = file
    return files


@app.get("/api/products/{pid}/firmware-source", dependencies=[Depends(auth)])
def list_firmware_source(pid: str):
    return {"files": list(firmware_sources(pid))}


@app.get("/api/products/{pid}/firmware-source/{path:path}", dependencies=[Depends(auth)])
def read_firmware_source(pid: str, path: str):
    file = firmware_sources(pid).get(path)
    if file is None:
        raise HTTPException(404, "固件源码文件不存在")
    with file.open("rb") as stream:
        contents = stream.read(FIRMWARE_SOURCE_MAX + 1)
    if len(contents) > FIRMWARE_SOURCE_MAX:
        raise HTTPException(413, "固件源码文件过大")
    return {"path": path, "text": contents.decode("utf-8", errors="replace")}


# ---------------- 产物 ----------------
GLOBS = ["reports/*.md", "reports/*.png", "pcb/poc_power/board/*.zip", "pcb/poc_power/board/*.kicad_pcb",
         "pcb/poc_power/board/*.step", "pcb/poc_power/board/*.txt", "pcb/poc_power/*.txt", "pcb/poc_power/*.json",
         "mech/*.step", "mech/*.png", "mech/lit-a-validation.json", "spec/*.csv", "spec/*.yaml", "fw/include/board_pins.h", "fw/include/lamp_config.h"]


@app.get("/api/products/{pid}/artifacts", dependencies=[Depends(auth)])
def artifacts(pid: str):
    ws = pdir(pid) / "workspace"
    out = []
    for g in GLOBS:
        for f in sorted(ws.glob(g)):
            if f.is_file():
                out.append({"path": str(f.relative_to(ws)), "size": f.stat().st_size,
                            "modified": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")})
    return out


@app.get("/api/products/{pid}/files/{path:path}", dependencies=[Depends(auth)])
def get_file(pid: str, path: str):
    ws = (pdir(pid) / "workspace").resolve()
    f = (ws / path).resolve()
    if ws not in f.parents or not f.is_file() or f.suffix not in ALLOWED_EXT:
        raise HTTPException(404, "文件不存在或不可下载")
    return FileResponse(f, filename=f.name)


@app.get("/api/products/{pid}/report", dependencies=[Depends(auth)])
def report(pid: str):
    p = pdir(pid) / "workspace/reports/run_all_report.md"
    if not p.exists():
        raise HTTPException(404, "尚无报告，请先运行流水线")
    return {"markdown": p.read_text(encoding="utf-8")}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
