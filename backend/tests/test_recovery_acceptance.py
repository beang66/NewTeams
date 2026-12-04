"""NewTeams' offline model failure, restart and normal resume contract."""
import json
import os
import subprocess
import sys
from pathlib import Path

from newteam.apps import create_app
from newteam.config import settings
from newteam.db import Store
from newteam.engine.runner import Runner
from newteam.llm import LLMError, registry
from conftest import wait_for

def refuse_network(event, args):
    if event == "socket.connect":
        raise RuntimeError("This test uses the project's offline model")

def phase(action, data):
    sys.addaudithook(refuse_network)
    settings.data_dir = data
    settings.ensure_dirs()
    store = Store(settings.db_path)
    runner = Runner(store)
    try:
        if action == "start":
            app = create_app(store, {"name":"편집팀 인터뷰", "model":"mock:demo", "policy":{"plan_approval":True}})
            def outage(model, request, config):
                raise LLMError("test-only temporary model outage")
            registry.PROVIDERS["mock"]["fn"] = outage
            run = runner.start(app,"고객 인터뷰의 첫 질문 세 개를 준비합니다.", template_id="doc_qa")
            run_id = run["id"]
            failed = wait_for(store,run_id,("failed","waiting","completed"))
            assert failed["status"]=="failed",failed["status"]
            assert "test-only temporary model outage" in str(failed.get("error"))
            (data/"recovery-id").write_text(run_id,encoding="utf8")
        else:
            run_id=(data/"recovery-id").read_text(encoding="utf8")
            assert store.get("runs",run_id)["status"]=="failed"
            runner.resume(run_id)
            resumed=wait_for(store,run_id,("waiting","failed","completed"))
            assert resumed["status"]=="waiting" and resumed["pending"]["kind"]=="plan_review",resumed["status"]
            for _ in range(5):
                if resumed["status"]!="waiting":break
                runner.respond(run_id,{"action":"approve"})
                resumed=wait_for(store,run_id,("waiting","failed","completed"))
            assert resumed["status"]=="completed",resumed["status"]
            assert resumed["final"] and len(store.list("runs"))==1
            print("same run; approval preserved; one completed record")
    finally:
        runner.pool.shutdown(wait=True)
        runner.checkpointer.conn.close()

def test_restart_after_model_failure(tmp_path):
    for action in ("start","resume"):
        subprocess.run([sys.executable,str(Path(__file__).resolve()),action,str(tmp_path)],check=True,timeout=60)

if __name__=="__main__":
    phase(sys.argv[1],Path(sys.argv[2]))
