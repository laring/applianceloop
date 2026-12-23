import json

import httpx
import pytest
from fastapi import HTTPException
from server import spec_assistant as guide


SOURCE = """# 工程 🟢
meta: {product_name: 风扇}
requirements:
  items:
    - {id: R1, text: 两档, verify: 功能测试} # 保留说明
mech:
  envelope_mm: {l: 150, w: 130, h: 210}
cost: {status: locked, target_bom_rmb: 9}
electrical: {power: {voltage_v: 5, mains_in_device: false}}
"""


def test_explain_draft():
    info, fields = guide.inspect_draft(SOURCE)
    assert "150 × 130 × 210" in info["sections"][2]["summary"]
    assert "5 V" in info["sections"][4]["summary"]
    assert info["issues"][0]["line"] == 5
    assert "cost.target_bom_rmb" not in fields
    assert "electrical.power.mains_in_device" not in fields
    for invalid in ("a: [1", "a: 1\na: 2", "a: &x [*x]", "- list"):
        with pytest.raises(HTTPException) as err:
            guide.inspect_draft(invalid)
        assert err.value.status_code == 400


def test_review_edits_are_scoped(monkeypatch):
    def model(prompt):
        assert "保留说明" not in prompt
        return json.dumps({"changes": [
            {"path": "requirements.items[0].verify", "value": "逐档检查", "reason": "可复现"},
            {"path": "requirements.items[0].verify", "value": "重复"},
            {"path": "cost.target_bom_rmb", "value": 1},
            {"path": "mech.envelope_mm.l", "value": -1},
            {"path": "electrical.power.mains_in_device", "value": True},
        ]}), "test"
    monkeypatch.setattr(guide, "ask_model", model)
    change, = guide.optimize(SOURCE, "")["changes"]
    offset = change["start"] * 2
    assert SOURCE.encode("utf-16-le")[:offset].decode("utf-16-le").endswith("verify: ")
    assert change["before"] == "功能测试" and change["after"] == '"逐档检查"'


def test_gateway_stream(monkeypatch):
    client = httpx.Client
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"configured": True, "model": "test"})
        assert request.url.path == "/api/ai/generate"
        return httpx.Response(200, text='event: delta\ndata: {"text":"first"}\n\nevent: delta\ndata: {"text":"second"}\n\nevent: done\ndata: {}\n\n')
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    assert guide.ask_model("test") == ("firstsecond", "test")
