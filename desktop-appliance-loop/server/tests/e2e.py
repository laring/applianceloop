"""Run real, isolated hardware builds: python server/tests/e2e.py [new evidence directory]."""
import base64
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile

import httpx

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ["lit-fan", "ambient-lamp", "humidifier", "desktop-humidifier"]


def verify(client, data):
    def call(method, path, **body):
        response = client.request(method, "/api" + path, json=body or None)
        response.raise_for_status()
        return response.json()

    products = {}
    for template in TEMPLATES + ["bad-lamp"]:
        source = "ambient-lamp" if template == "bad-lamp" else template
        pid = call("POST", "/products", name=template, template=source)["id"]
        route = f"/products/{pid}"
        if source == "ambient-lamp":
            saved = call("GET", route + "/spec")
            before, after = (("count: 12", "count: 24") if template == "bad-lamp"
                             else ("reset_us: 300", "reset_us: 600"))
            assert before in saved["spec"]
            call("PUT", route + "/spec", revision=saved["revision"],
                 spec=saved["spec"].replace(before, after, 1))
        products[template] = route

    pending = {}
    for name, route in products.items():
        run = call("POST", route + "/runs", stages=["spec"] if name == "bad-lamp" else [])
        pending[name] = "/runs/" + run["id"]
        print(name, run["id"], flush=True)
    assert client.post("/api" + products["lit-fan"] + "/runs", json={}).status_code == 409
    finished = {}
    deadline = time.monotonic() + 1800
    while pending and time.monotonic() < deadline:
        for name, url in list(pending.items()):
            run = call("GET", url)
            if run["status"] in ("done", "failed"):
                del pending[name]
                finished[name] = run
                print(name, run["status"], [(s["name"], s["status"]) for s in run["stages"]], flush=True)
        if pending:
            time.sleep(2)
    assert not pending, pending
    (data / "summary.json").write_text(json.dumps({
        k: {key: v[key] for key in ("id", "status", "product", "spec_revision")} |
           {"checks": [{key: s[key] for key in ("name", "status", "summary")} for s in v["stages"]]}
        for k, v in finished.items()
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = finished["bad-lamp"]
    assert bad["status"] == "failed" and any(
        row["name"] == "spec" and row["status"] == "FAIL" for row in bad["stages"])
    assert client.get(f"/api/runs/{bad['id']}/pcb").status_code == 404
    for name in TEMPLATES:
        run = finished[name]
        assert run["status"] == "done", (name, run.get("error"))
        expected = call("GET", products[name])["stages"]
        assert [s["name"] for s in run["stages"]] == [s["name"] for s in expected]
        assert all(s["status"] == "PASS" for s in run["stages"] if s["name"] != "qualification"), name
        if name == "desktop-humidifier":
            check = next(s for s in run["stages"] if s["name"] == "qualification")
            assert "待确认" in check["summary"], "New workspace must not claim physical sign-off"
        url = "/runs/" + run["id"]

        def package(kind):
            return base64.b64decode(call("GET", url + "/" + kind)["base64"], validate=True)

        with zipfile.ZipFile(io.BytesIO(package("firmware"))) as fw:
            assert fw.testzip() is None and fw.read("lit.elf").startswith(b"\x7fELF")
            if name == "ambient-lamp":
                assert b"480U" in fw.read("lamp_config.h")
            if name == "humidifier":
                assert b"HUMI_TH_SHORT" in fw.read("humi_config.h")
        with zipfile.ZipFile(io.BytesIO(package("pcb"))) as pcb:
            assert pcb.testzip() is None
            assert json.loads(pcb.read("checks.json"))["spec_revision"] == run["spec_revision"]
            fab = pcb.read("pcb/poc_power/board/lit_fab.zip")
            with zipfile.ZipFile(io.BytesIO(fab)) as files:
                assert files.testzip() is None and any(path.endswith(".drl") for path in files.namelist())
        assert b"unit_cost_rmb" in package("bom")
        assembly = next(a["path"] for a in run["artifacts"]
                        if a["stage"] == "assembly" and a["path"].lower().endswith(".step"))
        response = client.get(f"/api{url}/files/{assembly}")
        assert response.status_code == 200 and b"ISO-10303-21" in response.content[:128]
        print(name, "firmware, PCB, BOM and STEP verified", flush=True)


def main():
    if len(sys.argv) > 1:
        data = Path(sys.argv[1]).resolve()
        data.mkdir()
    else:
        data = Path(tempfile.mkdtemp(prefix="appliance-acceptance-"))
    print("Evidence", data, flush=True)
    port = int(os.environ.get("APPLIANCE_TEST_PORT", "51388"))
    token = secrets.token_urlsafe(32)
    env = dict(os.environ, PLATFORM_DATA=str(data), PLATFORM_TOKEN=token,
               APPLIANCE_LOCAL_WORKBENCH="0", PLATFORM_WORKERS="3", PYTHONUTF8="1")
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app", "--host",
                               "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=60,
                          headers={"Authorization": "Bearer " + token}) as client:
            for _ in range(100):
                assert server.poll() is None, "Test service exited"
                try:
                    if client.get("/api/templates").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(.3)
            else:
                raise RuntimeError("Test service did not become ready")
            verify(client, data)
    finally:
        server.terminate()
        server.wait(20)


if __name__ == "__main__":
    main()
