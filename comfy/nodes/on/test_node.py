"""ComfyUI 켜기·끄기: 가짜 ComfyUI 프로그램(파이썬으로 여는 작은 서버)을 진짜로 켜고 끔."""
from pathlib import Path
import shutil
import socket
import sys

import pytest

from common import jobs, run_code, workflow

FAKE = '''
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
print("starting")
if "BROKEN": sys.exit("no torch")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"/queue": {"queue_running": BUSY, "queue_pending": []}, "/models": ["vae"], "/models/vae": ["a.safetensors"]}[self.path]).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
'''


@pytest.fixture
def comfy(noda, tmp_path, monkeypatch):
    noda.use_pack(Path(__file__).parents[2])
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        port = one.getsockname()[1]
    home = tmp_path / "설치 자리"
    (home / "ComfyUI").mkdir(parents=True)
    python = home / "python.exe"
    python.write_bytes(b"x")

    def make(broken=False, busy="[]"):
        (home / "ComfyUI" / "main.py").write_text(FAKE.replace('"BROKEN"', str(broken)).replace("BUSY", busy), encoding="utf-8")
        noda.override(**{"packs.comfy.url": f"http://127.0.0.1:{port}", "packs.comfy.comfy_python": str(python)})
    make()
    real = run_code._program
    monkeypatch.setattr(run_code, "_program", lambda name: sys.executable if name == "comfy_python" else real(name))  # 가짜 python.exe 대신
    from common import packs
    packs.mount()
    from noda_packs.comfy import api
    monkeypatch.setattr(api, "LOOK_S", 0.1)
    noda.make, noda.home, noda.url = make, home, f"http://127.0.0.1:{port}"
    yield noda
    run_code.close("comfyui")


def test_turns_it_on_uses_it_and_turns_it_off(comfy, s):
    flow = comfy.flow("f", s("05_on", "comfy/on", params={"models": ["a.safetensors"]}), s("10_use", "noop", uses=["comfy"]), s("15_again", "comfy/on"), s("20_off", "comfy/off"), s("25_off2", "comfy/off"))
    assert workflow.look(flow).errors == []
    job = comfy.start(flow)
    assert comfy.status(job) == "done", jobs.why_failed(comfy.job(job))  # 꺼져 있어도 시작 전 점검에서 막히지 않음
    assert [row["message"] for row in comfy.con.execute("SELECT message FROM steps WHERE job_id=? ORDER BY id", (job,)) if row["message"]] == ["ComfyUI를 켬", "이미 켜져 있음", "ComfyUI를 끔", "NoDA가 켠 것이 아니라 그대로 둠"]
    assert not run_code.launched("comfyui")


def test_without_the_node_it_still_stops_before_starting(comfy, s):
    job = comfy.start(comfy.flow("f", s("05_use", "noop", uses=["comfy"]), s("10_on", "comfy/on")))
    assert comfy.status(job) == "failed" and "꺼져 있음" in jobs.why_failed(comfy.job(job))


def test_started_early_and_waited_for_later(comfy, s):
    flow = comfy.flow("f", s("05_early", "comfy/on", params={"wait": False}), s("10_on", "comfy/on"), s("15_use", "noop", uses=["comfy"]))
    job = comfy.start(flow)
    assert comfy.status(job) == "done", jobs.why_failed(comfy.job(job))
    assert "기다리지 않고" in comfy.con.execute("SELECT message FROM steps WHERE job_id=? AND step='early'", (job,)).fetchone()[0] and run_code.launched("comfyui")


def test_on_the_dashboard(comfy):
    from common import apps
    look = lambda: {one["name"]: one["state"] for one in apps.look(apps.load())}["comfyui"]
    assert look() == "off" and "켜는 중" in apps.turn("comfyui", True)
    while look() == "starting":
        pass
    assert look() == "on" and "이미" in apps.turn("comfyui", True)
    (comfy.data / "programs" / "comfyui.json").rename(comfy.data / "programs" / "x.json")  # 사람이 켠 것처럼: 주소로 찾아 끔
    assert "껐습니다" in apps.turn("comfyui", False) and look() == "off"
    comfy.make(busy="[[0, 'x']]")
    apps.turn("comfyui", True)
    while look() == "starting":
        pass
    with pytest.raises(ValueError, match="일하는 중"):
        apps.turn("comfyui", False)
    comfy.override(**{"packs.comfy.url": comfy.url, "packs.comfy.comfy_python": ""})
    run_code.close("comfyui")
    assert look() == "none"


def test_busy_is_left_on(comfy, s):
    comfy.make(busy="[[0, 'x']]")
    job = comfy.start(comfy.flow("f", s("05_on", "comfy/on"), s("10_off", "comfy/off")))
    assert comfy.status(job) == "done" and run_code.launched("comfyui")


def test_what_is_wrong_is_told_apart(comfy, s):
    flow = comfy.flow("f", s("05_on", "comfy/on", retries=0, params={"models": ["a.safetensors", "b.safetensors"]}))
    assert "모델 파일이 없음: b.safetensors" in jobs.why_failed(comfy.job(comfy.start(flow)))
    run_code.close("comfyui")
    comfy.make(broken=True)
    assert "켜지다 꺼짐" in (why := jobs.why_failed(comfy.job(comfy.start(flow)))) and "no torch" in why
    shutil.rmtree(comfy.home)
    assert "그 자리에 없음" in jobs.why_failed(comfy.job(comfy.start(flow)))
    comfy.override(**{"packs.comfy.url": comfy.url, "packs.comfy.comfy_python": ""})
    assert "어디에 설치되어 있는지 모름" in jobs.why_failed(comfy.job(comfy.start(flow)))
