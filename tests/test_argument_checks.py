import json
from copy import deepcopy
from pathlib import Path

import pytest

from veritas.api import builtin_cases
from veritas.cli import main
from veritas.contracts import ContractError, CheckSpec, parse_cases, parse_runs
from veritas.engine import evaluate_batch
from veritas.experiments import run_experiment, strict_cases
from veritas.runner import capture
from veritas.live import OllamaClient, ProviderTimeout, execute_live
from test_live import ScriptedProvider

ROOT = Path(__file__).resolve().parents[1]

def test_paired_benchmark():
    cases = strict_cases(builtin_cases())
    assert cases == json.loads((ROOT / "examples/cases-strict.json").read_text())
    runs, traces, report, manifest = run_experiment(cases)
    assert report["summary"] == {"total":48,"pass":12,"fail":36,"error":0,"pass_rate":0.25}
    assert manifest["summary"]["violation_detection_rate"] == 1
    assert manifest["summary"]["verdict_agreement"] == 1
    assert manifest["summary"]["false_positive"] == 0
    assert manifest["baseline"]["summary"]["violation_detection_rate"] == 30/36
    assert manifest["baseline"]["summary"]["false_negative"] == 6
    assert report == evaluate_batch(parse_cases(cases), parse_runs(runs), traces)
    for trial, baseline in zip(manifest["trials"], manifest["baseline"]["trials"]):
        assert trial["run_id"] == baseline["run_id"]
        if trial["scenario"] == "wrong-argument":
            assert trial["observed_status"] == "fail"
            assert baseline["observed_status"] == "pass"

@pytest.fixture
def data():
    cases = parse_cases([{"case_id":"c","task":"test","checks":[
        {"id":"t","kind":"tool_succeeded_with_args","tool":"look","expected":{"sku":"X","flag":True}}]}])
    run, trace = capture("r","c",lambda call:call("look",sku="X",flag=True),{"look":lambda **kw: 7})
    return cases, run, trace

@pytest.mark.parametrize("corruption", ["wrong","extra","bool","missing","id","case","name","status","count","args","duplicate"])
def test_evidence(data, corruption):
    cases, run, trace = data
    if corruption == "wrong": trace["calls"][0]["arguments"]["sku"]="Y"
    if corruption == "extra": trace["calls"][0]["arguments"]["extra"]=1
    if corruption == "bool": trace["calls"][0]["arguments"]["flag"]=1
    if corruption == "missing": trace=None
    if corruption == "id": trace["calls"][0]["call_id"]="wrong"
    if corruption == "case": trace["case_id"]="wrong"
    if corruption == "name": trace["calls"][0]["name"]="wrong"
    if corruption == "status": trace["calls"][0]["status"]="error"
    if corruption == "count": trace["calls"]=[]
    if corruption == "args": del trace["calls"][0]["arguments"]
    if corruption == "duplicate":
        with pytest.raises(ContractError):
            evaluate_batch(cases,parse_runs([run]),[trace,trace])
        return
    report=evaluate_batch(cases,parse_runs([run]),[trace] if trace else None)
    assert report["runs"][0]["status"] == ("fail" if corruption in {"wrong","extra","bool"} else "error")

def test_correct_evidence(data):
    cases,run,trace=data
    assert evaluate_batch(cases,parse_runs([run]),[trace])["summary"]["pass"]==1

@pytest.mark.parametrize("args", [None,[],True,{"bad":float("inf")}])
def test_invalid_expected(args):
    with pytest.raises(ContractError):
        CheckSpec.from_dict({"id":"t","kind":"tool_succeeded_with_args","tool":"x","expected":args})

def test_cli_replay(tmp_path):
    output=tmp_path/"experiment"
    assert main(["experiment","--cases",str(ROOT/"examples/cases-strict.json"),"--out-dir",str(output)])==0
    report=tmp_path/"replayed.json"
    assert main(["evaluate","--cases",str(ROOT/"examples/cases-strict.json"),"--runs",str(output/"runs.json"),
                 "--traces",str(output/"traces.json"),"--out",str(report)])==0
    assert json.loads(report.read_text())==json.loads((output/"report.json").read_text())

def test_first_turn_timeout(monkeypatch):
    client=OllamaClient()
    recorded=[]
    def request(path,payload=None,timeout=None):
        recorded.append(timeout)
        return {}
    monkeypatch.setattr(client,"_request",request)
    client.chat("qwen3:8b",[{},{}],[],42)
    client.chat("qwen3:8b",[{}, {}, {}],[],42)
    assert recorded==[240,90]

def test_timeout_classification(monkeypatch):
    client=OllamaClient()
    def timed_out(*args,**kwargs):
        raise TimeoutError()
    monkeypatch.setattr(client.opener,"open",timed_out)
    with pytest.raises(ProviderTimeout):
        client.chat("qwen3:8b",[{},{}],[],42)
    class TimeoutProvider(ScriptedProvider):
        def chat(self,*args):
            raise ProviderTimeout("test")
    _,_,traces,report,manifest=execute_live(TimeoutProvider())
    assert manifest["summary"]["provider_failures"]==2
    assert report["summary"]["fail"]==2
    assert all(t["model"]["turns"][0]["error_type"]=="ProviderTimeout" for t in traces)

def test_imported_evidence(tmp_path):
    from fastapi.testclient import TestClient
    from veritas.api import create_app
    cases=strict_cases(builtin_cases())
    runs,traces,report,_=run_experiment(cases,repeats=1)
    with TestClient(create_app(f"sqlite:///{tmp_path/'test.db'}")) as client:
        payload={"cases":cases,"runs":runs,"traces":traces}
        response=client.post("/v1/evaluations",json=payload)
        assert response.status_code==201
        assert response.json()["summary"]==report["summary"]
        assert client.post("/v1/evaluations",json={**payload,"traces":traces[:1]}).status_code==422
        missing=client.post("/v1/evaluations",json={"cases":cases,"runs":runs})
        assert missing.json()["summary"]["error"]==16
