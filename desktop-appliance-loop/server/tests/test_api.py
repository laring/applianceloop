import os, subprocess, sys, tempfile, time
DATA = tempfile.TemporaryDirectory()
os.environ["PLATFORM_DATA"] = DATA.name
os.environ["PLATFORM_TOKEN"] = "disposable-test-token"
from fastapi.testclient import TestClient
from server import app as A

c = TestClient(A.app, headers={"Authorization": "Bearer disposable-test-token"})


def mk(name="测试产品", tpl="blank"):
    r = c.post("/api/products", json={"name": name, "template": tpl})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def wait(rid, t=20):
    for _ in range(t * 10):
        r = c.get(f"/api/runs/{rid}").json()
        if r["status"] in ("done", "failed"):
            return r
        time.sleep(0.1)
    raise AssertionError("任务超时")


def test_local_workbench_only_for_direct_browser_requests(monkeypatch):
    import pytest
    from fastapi import HTTPException, Request

    def request(method="GET", host="127.0.0.1:8010", client="127.0.0.1", **extra):
        headers = {"host": host, "sec-fetch-site": "same-origin", "x-appliance-workbench": "1", **extra}
        return Request({"type": "http", "method": method, "server": ("127.0.0.1", 8010),
                        "client": (client, 45000), "headers": [(k.encode(), v.encode()) for k, v in headers.items()]})

    monkeypatch.setattr(A, "LOCAL_WORKBENCH", False)
    with pytest.raises(HTTPException) as denied:
        A.auth(request(), "")
    assert denied.value.status_code == 401

    monkeypatch.setattr(A, "LOCAL_WORKBENCH", True)
    A.auth(request(), "")
    A.auth(request("POST", origin="http://127.0.0.1:8010"), "")
    for req in (request("POST"), request(host="other.test:8010"), request(client="192.168.1.2"),
                request(origin="http://other.test"), request(forwarded="for=192.168.1.2"),
                request(**{"x-forwarded-for": "127.0.0.1"}), request(**{"sec-fetch-site": "cross-site"}),
                request(**{"x-appliance-workbench": ""})):
        with pytest.raises(HTTPException) as denied:
            A.auth(req, "")
        assert denied.value.status_code == 401
    monkeypatch.setattr(A, "TOKEN", "")
    A.auth(request(), "")


def test_health_and_templates():
    assert c.get("/api/health").json()["ok"]
    assert c.get("/api/cases", headers={"Authorization": ""}).status_code == 401
    cases = c.get("/api/cases").json()["cases"]
    assert [item["template"] for item in cases] == ["lit-fan", "ambient-lamp", "desktop-humidifier"]
    assert all(A.yaml.safe_load(item["spec"])["meta"] for item in cases)
    assert {t["id"] for t in c.get("/api/templates").json()} >= {"lit-fan", "ambient-lamp", "blank"}


def test_blank_flow_and_spec_validation():
    pid = mk()
    assert any(p["id"] == pid for p in c.get("/api/products").json())
    assert c.put(f"/api/products/{pid}/spec", json={"spec": "a: [1"}).status_code == 400
    assert c.put(f"/api/products/{pid}/spec", json={"spec": "- 1\n- 2"}).status_code == 400
    r = c.post(f"/api/products/{pid}/runs", json={})
    assert r.status_code == 202
    res = wait(r.json()["id"])
    assert res["status"] == "done" and {s["name"] for s in res["stages"]} >= {"parse", "requirements", "safety"}


def test_safety_gate_fails_for_mains_without_review():
    pid = mk("市电产品")
    spec = "meta: {product_name: x}\nrequirements: {items: []}\nelectrical: {power: {mains_in_device: true}}\n"
    c.put(f"/api/products/{pid}/spec", json={"spec": spec})
    res = wait(c.post(f"/api/products/{pid}/runs", json={}).json()["id"])
    assert res["status"] == "failed" and any(s["name"] == "safety" and s["status"] == "FAIL" for s in res["stages"])


def test_unknown_stage_and_path_traversal():
    pid = mk()
    assert c.post(f"/api/products/{pid}/runs", json={"stages": ["rm -rf"]}).status_code == 400
    assert c.get(f"/api/products/{pid}/files/../../meta.json").status_code in (404, 400)
    assert c.get(f"/api/products/{pid}/files/%2e%2e/%2e%2e/meta.json").status_code in (404, 400)
    assert c.get("/api/products/..%2f..%2fetc/spec").status_code == 404
    assert c.get("/api/products/NOPE/spec").status_code == 404


def test_delete_only_selected_project():
    first = mk("same name")
    second = mk("same name")
    url = f"/api/products/{first}"
    assert c.delete(url, headers={"Authorization": ""}).status_code == 401
    assert c.delete(url).json() == {"deleted": first}
    assert c.get(url).status_code == c.delete(url).status_code == 404
    ids = {p["id"] for p in c.get("/api/products").json()}
    assert first not in ids and second in ids
    assert c.get(f"/api/products/{second}/spec").status_code == 200


def test_only_one_active_run_per_product(monkeypatch):
    pid = mk()
    monkeypatch.setattr(A.EXEC, "submit", lambda *a, **k: None)      # 任务停在 queued
    assert c.post(f"/api/products/{pid}/runs", json={}).status_code == 202
    assert c.post(f"/api/products/{pid}/runs", json={}).status_code == 409
    assert c.delete(f"/api/products/{pid}").status_code == 409


def test_auth_token(monkeypatch):
    monkeypatch.setattr(A, "TOKEN", "secret")
    assert c.get("/api/products", headers={"Authorization": ""}).status_code == 401
    assert c.get("/api/products", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/api/products", headers={"Authorization": "Bearer secret"}).status_code == 200
    assert c.get("/api/health").status_code == 200
    monkeypatch.setattr(A, "TOKEN", "")
    assert c.get("/api/products").status_code == 503


def test_expand_dependencies():
    assert A.expand(["assembly"]) == ["netlist", "board", "assembly"]
    assert A.expand(["fw-build"]) == ["timing", "pins", "fw-build"]
    assert A.expand(["fw-test"]) == ["timing", "fw-test"]


def test_lamp_workspace_is_assembled_from_shared_and_specific_parts():
    pid = mk("夜灯", "ambient-lamp")
    ws = A.DATA / "products" / pid / "workspace"
    assert (ws / "pipeline.yaml").exists() and (ws / "pcb/lamp_netlist.py").exists()          # 品类专属件
    assert (ws / "pcb/build_board.py").exists() and (ws / "fw/data/stm32c011f6_tssop20.yaml").exists()   # 共享件
    assert not (ws / "pcb/power_block.py").exists()                                           # 不带风扇专属件
    assert "ring_radius_mm" in c.get(f"/api/products/{pid}/spec").json()["spec"]


def test_spec_revisions_preserve_run_inputs():
    pid = mk()
    route = f"/api/products/{pid}/spec"
    initial = c.get(route).json()
    assert len(initial["revision"]) == 64

    updated = c.put(route, json={**initial, "spec": initial["spec"] + "\n# reviewed\n"})
    assert updated.status_code == 200
    revision = updated.json()["revision"]
    assert revision != initial["revision"]
    stale = c.put(route, json={**initial, "spec": initial["spec"] + "\n# stale edit\n"})
    assert stale.status_code == 409
    assert c.get(route).json()["revision"] == revision
    assert c.get(route + "/versions/" + initial["revision"]).json() == initial

    queued = c.post(f"/api/products/{pid}/runs", json={})
    assert queued.status_code == 202
    assert queued.json()["spec_revision"] == revision
    done = wait(queued.json()["id"])
    assert done["status"] == "done"
    assert done["spec_revision"] == revision
    current = c.get(route).json()
    later = c.put(route, json={**current, "spec": current["spec"] + "\n# next revision\n"})
    assert later.status_code == 200
    assert c.get(route + "/versions/" + revision).json() == current



def test_stage_three_constraints_revisions_and_checks():
    pid = mk("约束验收风扇", "lit-fan")
    root = f"/api/products/{pid}"
    route = root + "/constraints"
    initial = c.get(route).json()
    fields = {item["key"]: item for item in initial["fields"]}
    assert fields["mech.fan_frame.size_mm"]["value"] == 92
    assert fields["firmware.startup_state"]["value"] == "off"
    assert any(item["id"] == "Q21" and item["text"] for item in initial["market_questions"])
    invalid = c.put(route, json={"revision": initial["revision"], "changes": {"not.a.constraint": 1}})
    assert invalid.status_code == 422

    updated = c.put(route, json={"revision": initial["revision"], "changes": {"mech.fan_frame.size_mm": 180}})
    assert updated.status_code == 200, updated.text
    version = updated.json()["revision"]
    assert c.get(route + "/versions/" + initial["revision"]).json() == initial
    assert c.get(route + "/versions/" + version).json() == updated.json()
    spec = c.get(root + "/spec").json()["spec"]
    parsed = A.yaml.safe_load(spec)
    assert parsed["mech"]["fan_frame"]["size_mm"] == parsed["electrical"]["load"]["fan"]["size_mm"] == 180
    assert "# Q17" in spec

    conflict = c.put(route, json={"revision": initial["revision"], "changes": {"mech.fan_frame.size_mm": 93}})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "REVISION_CONFLICT"
    conflict = c.post(root + "/runs", json={"revision": initial["revision"], "stages": ["spec", "pins"]})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "REVISION_CONFLICT"

    queued = c.post(root + "/runs", json={"revision": version, "stages": ["spec", "pins"]})
    assert queued.status_code == 202, queued.text
    failure = wait(queued.json()["id"])
    assert failure["status"] == "failed" and failure["spec_revision"] == version
    assert any(item["name"] == "spec" and item["status"] == "FAIL" and item["feedback"] for item in failure["stages"])

    restored = c.put(route, json={"revision": version, "changes": {"mech.fan_frame.size_mm": 92}})
    assert restored.status_code == 200, restored.text
    queued = c.post(root + "/runs", json={"revision": restored.json()["revision"], "stages": ["spec", "pins"]})
    assert queued.status_code == 202, queued.text
    passed = wait(queued.json()["id"])
    assert passed["status"] == "done" and passed["spec_revision"] == restored.json()["revision"]
    assert {item["name"] for item in passed["stages"] if item["status"] == "PASS"} >= {"spec", "pins"}

def test_humidifier_pipeline_keeps_its_dependencies_and_review_fields(monkeypatch):
    pid = mk("加湿器验收", "desktop-humidifier")
    ws = A.DATA / "products" / pid / "workspace"
    assert (ws / "pcb/humidifier_netlist.py").is_file()
    assert (ws / "mech/humidifier_assembly.py").is_file()
    assert not (ws / "pcb/power_block.py").exists()
    prefix = f"/api/products/{pid}"
    spec = c.get(prefix + "/spec").json()["spec"]
    assert "dry_max_delta_ff: null" in spec and "wet_min_delta_ff: null" in spec
    items = c.get(prefix + "/questions").json()
    assert [q["id"] for q in items] == ["QH01", "QH02", "QH03", "QH04"]
    assert {f["key"] for f in items[1]["fields"]} == {
        "dry_max_delta_ff", "wet_min_delta_ff", "disconnect_test", "source",
    }
    monkeypatch.setattr(A.EXEC, "submit", lambda *args: None)
    response = c.post(prefix + "/runs", json={"stages": ["assembly"]})
    assert response.status_code == 202
    result = response.json()
    assert result["status"] == "queued"
    assert result["only"] == ["spec", "pins", "netlist", "board", "assembly"]


def test_humidifier_reviews_write_validated_numbers_and_keep_history():
    pid = mk("加湿器实测回归", "desktop-humidifier")
    ws = A.DATA / "products" / pid / "workspace"
    prefix = f"/api/products/{pid}"
    original = A.yaml.safe_load(c.get(prefix + "/spec").json()["spec"])
    old_review = {"by": "历史核对人", "at": "2026-01-01T12:00:00", "values": {"source": "仅文字记录"}}
    for question in original["open_questions"]:
        question.update(status="closed", confirmation={**old_review, "values": dict(old_review["values"])})
    old_spec = A.yaml.safe_dump(original, allow_unicode=True, sort_keys=False)
    assert c.put(prefix + "/spec", json={"spec": old_spec}).status_code == 200

    def verify_script(name):
        result = subprocess.run(
            [sys.executable, f"scripts/{name}.py"], cwd=ws, capture_output=True,
            encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"},
        )
        assert result.returncode == 0, result.stderr or result.stdout
        return result.stdout

    def confirm(qid, values):
        item = next(row for row in c.get(prefix + "/questions").json() if row["id"] == qid)
        return c.post(prefix + f"/questions/{qid}/confirm", json={
            "values": values, "verified": True, "confirmed_by": "测试核对人", "revision": item["revision"],
        })

    questions = c.get(prefix + "/questions").json()
    assert all(q["confirmation"] is None and q["history"] == [old_review] for q in questions[:2])
    assert all(q["confirmation"] == old_review for q in questions[2:])
    assert "0 FAIL, 2 WARN" in verify_script("check_spec")
    assert "QH01、QH02" in verify_script("qualification")
    header = ws / "fw/include/humidifier_config.h"
    assert "HUM_LEVEL_CALIBRATED 0" in header.read_text()

    power = {"startup_peak_a": "0.62", "minimum_vbus_v": "4.85", "power_test": "测试夹具",
             "cc_test": "测试夹具", "source": "合成试验记录"}
    assert confirm("QH01", {**power, "startup_peak_a": "5v"}).status_code == 400
    assert confirm("QH01", {**power, "minimum_vbus_v": "4.2"}).status_code == 400
    level = {"dry_max_delta_ff": "2000", "wet_min_delta_ff": "3200",
             "disconnect_test": "测试夹具", "source": "合成试验记录"}
    assert confirm("QH02", {**level, "wet_min_delta_ff": "2200"}).status_code == 400
    assert c.get(prefix + "/spec").json()["spec"] == old_spec

    for qid, values in (("QH01", power), ("QH02", level)):
        response = confirm(qid, values)
        assert response.status_code == 200, response.text
        assert response.json()["item"]["history"] == [old_review]
    confirmed = A.yaml.safe_load(c.get(prefix + "/spec").json()["spec"])
    assert confirmed["electrical"]["atomizer"]["startup_peak_a"] == 0.62
    assert confirmed["electrical"]["atomizer"]["minimum_vbus_v"] == 4.85
    assert confirmed["electrical"]["level"]["dry_max_delta_ff"] == 2000
    assert confirmed["open_questions"][1]["confirmation_history"] == [old_review]
    assert "0 FAIL, 0 WARN" in verify_script("check_spec")
    assert "[WARN]" not in verify_script("qualification")
    assert "HUM_WET_THRESHOLD_FF (2600)" in header.read_text()

    confirmed["electrical"]["level"]["capdac_steps"] = [1, 0]
    assert c.put(prefix + "/spec", json={"spec": A.yaml.safe_dump(confirmed)}).status_code == 200
    assert "QH02" in verify_script("check_spec")
    assert "HUM_LEVEL_CALIBRATED 0" in header.read_text()


def test_stage_selection_and_artifacts_stay_with_their_run(tmp_path, monkeypatch):
    pid = mk("风扇", "lit-fan")
    assert c.post(f"/api/products/{pid}/runs", json={"stages": ["timing"]}).status_code == 400
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "run_all.py").write_text(
        "import json, uuid\n"
        "from pathlib import Path\n"
        "for name in ('tools', 'pins'):\n"
        "    if name == 'pins':\n"
        "        Path('fw/include/board_pins.h').write_text(uuid.uuid4().hex)\n"
        "    print('@@STAGE ' + json.dumps(dict(name=name, title=name, status='PASS', "
        "seconds=0.1, summary='ok', log='tool output')))\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(A, "REPO", tmp_path)

    def run_pins():
        response = c.post(f"/api/products/{pid}/runs", json={"stages": ["pins"]})
        assert response.status_code == 202
        run = wait(response.json()["id"])
        assert run["status"] == "done"
        assert [s["name"] for s in run["stages"]] == ["tools", "pins"]
        assert run["stages"][1]["log"] == "tool output"
        artifact, = run["artifacts"]
        assert artifact["stage"] == "pins"
        return f"/api/runs/{run['id']}/files/{artifact['path']}"

    first = run_pins()
    old_content = c.get(first).text
    second = run_pins()
    assert c.get(second).text != old_content
    assert c.get(first).text == old_content


def test_question_records_persist_without_closing_open_spec_question():
    fan = mk("选型表测试", "lit-fan")
    lamp = mk("选型表隔离测试", "ambient-lamp")
    fan_api = f"/api/products/{fan}"
    lamp_api = f"/api/products/{lamp}"
    original = c.get(fan_api + "/spec").json()["spec"]
    item, = c.get(fan_api + "/questions").json()
    assert item["id"] == "Q21" and item["values"] == {}
    assert item["candidate"] == "Noctua NF-A9 5V PWM"

    values = {"model": "用户录入型号", "startup_test": "样机待到货"}
    assert c.put(fan_api + "/questions/Q21", json={"values": values}).json() == {"values": values}
    assert c.get(fan_api + "/questions").json()[0]["values"] == values
    assert c.get(fan_api + "/spec").json()["spec"] == original
    assert c.put(fan_api + "/questions/Q21", json={"values": {"after": "未知字段"}}).status_code == 400
    assert c.put(lamp_api + "/questions/Q21", json={"values": values}).status_code == 404
    assert [q["id"] for q in c.get(lamp_api + "/questions").json()] == ["Q1", "Q2", "Q3"]


def test_fan_question_confirmation_requires_real_records_and_updates_spec():
    pid = mk("确认流程", "lit-fan")
    path = f"/api/products/{pid}"
    original = c.get(path + "/spec").json()["spec"]
    item, = c.get(path + "/questions").json()
    values = {field["key"]: field["reference"] for field in item["fields"]}
    confirm = path + "/questions/Q21/confirm"
    body = {"values": values, "confirmed_by": "核对人员", "verified": True, "revision": item["revision"]}
    incomplete = c.post(confirm, json=body)
    assert incomplete.status_code == 400 and "起转实测" in incomplete.json()["detail"]
    values.update(pwm_test="测试副本 PWM 核对记录", startup_test="测试副本起转核对记录")
    assert c.post(confirm, json={**body, "verified": False}).status_code == 400
    assert c.get(path + "/spec").json()["spec"] == original

    changed = original + "\n# 并行编辑保留\n"
    assert c.put(path + "/spec", json={"spec": changed}).status_code == 200
    assert c.post(confirm, json=body).status_code == 409
    body["revision"] = c.get(path + "/questions").json()[0]["revision"]
    confirmed = c.post(confirm, json=body)
    assert confirmed.status_code == 200, confirmed.text
    result = c.get(path + "/spec").json()["spec"]
    original_doc = A.yaml.safe_load(original)
    expected = next(q for q in original_doc["open_questions"] if q["id"] == "Q21")
    before_confirmation = confirmed.json()["item"]["confirmation"]
    expected.update(status="closed", confirmation=before_confirmation)
    original_doc["electrical"]["load"]["fan"]["model"] = values["model"]
    assert A.yaml.safe_load(result) == original_doc
    assert result.endswith("\n# 并行编辑保留\n")
    assert "# 关闭后将 status 改为 closed" in result
    closed, = c.get(path + "/questions").json()
    assert closed["confirmation"]["by"] == "核对人员" and closed["values"] == values
    assert c.put(path + "/questions/Q21", json={"values": values}).status_code == 409


def test_can_confirm_a_block_style_question_without_an_explicit_status():
    pid = mk()
    path = f"/api/products/{pid}"
    source = "meta: {product_name: x}\nrequirements: {items: []}\nopen_questions:\n  - id: Q1\n    text: 核对 # 保留说明\n"
    assert c.put(path + "/spec", json={"spec": source}).status_code == 200
    item, = c.get(path + "/questions").json()
    response = c.post(path + "/questions/Q1/confirm", json={
        "values": {"result": "已核对", "source": "试验记录"}, "confirmed_by": "核对人员",
        "verified": True, "revision": item["revision"],
    })
    assert response.status_code == 200, response.text
    assert "# 保留说明" in response.json()["spec"]
    assert A.yaml.safe_load(response.json()["spec"])["open_questions"][0]["status"] == "closed"


def test_electrode_template_stage_dependencies_and_download():
    assert "humidifier" in {row["id"] for row in c.get("/api/templates").json()}
    pid = mk("电极水位检测", "humidifier")
    route = f"/api/products/{pid}"
    workspace = A.DATA / "products" / pid / "workspace"
    assert (workspace / "mech/humidifier_assembly.py").is_file()
    assert not (workspace / "scripts/qualification.py").exists()
    assert c.post(route + "/runs", json={"stages": ["qualification"]}).status_code == 400
    initial = c.get(route + "/spec").json()
    result = c.post(route + "/runs", json={"stages": ["timing"], "revision": initial["revision"]})
    assert result.status_code == 202
    run = wait(result.json()["id"], 60)
    assert run["status"] == "done" and run["only"] == ["spec", "timing"]
    header = "fw/include/humi_config.h"
    assert any(a["path"] == header and a["stage"] == "timing" for a in run["artifacts"])
    file_url = f"/api/runs/{run['id']}/files/{header}"
    assert c.get(file_url, headers={"Authorization": ""}).status_code == 401
    assert "HUMI_TH_LOW" in c.get(file_url).text
    updated = initial["spec"].replace("bipolar: true", "bipolar: false")
    assert c.put(route + "/spec", json={**initial, "spec": updated}).status_code == 200
    failed = wait(c.post(route + "/runs", json={"stages": ["timing"]}).json()["id"], 60)
    assert failed["status"] == "failed"
    assert not any(a["path"] == header for a in failed["artifacts"])
    assert "HUMI_TH_LOW" in c.get(file_url).text


def test_generic_water_risk_is_not_cleared_by_string_false():
    pid = mk()
    spec = 'meta: {hazards: [water]}\nrequirements: {items: []}\ncompliance: {safety_review_required: "false"}'
    checks = c.put(f"/api/products/{pid}/spec", json={"spec": spec}).json()["checks"]
    assert next(row for row in checks if row["name"] == "safety")["status"] == "FAIL"


def test_planning_import_preserves_yaml_and_initial_revision():
    spec = 'meta: {product_name: "a: b #1"}\nrequirements: {items: []}\n'
    created = c.post("/api/products", json={"template": "blank", "name": "plan", "spec": spec})
    assert created.status_code == 201
    saved = c.get(f"/api/products/{created.json()['id']}/spec").json()
    assert saved == {"spec": spec, "revision": A.revision_of(spec.encode("utf-8"))}


def test_fan_api_matches_cli_default_order():
    import ast

    module = ast.parse((A.REPO / "scripts/run_all.py").read_text(encoding="utf-8"))
    default = next(ast.literal_eval(row.value) for row in module.body if isinstance(row, ast.Assign)
                   and getattr(row.targets[0], "id", "") == "DEFAULT")
    assert [row["name"] for row in A.stages_for("lit-fan")] == default
