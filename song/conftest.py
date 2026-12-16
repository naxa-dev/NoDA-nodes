"""노래 묶음의 시험: 가짜 ComfyUI(127.0.0.1)와 가짜 귀. GPU도 진짜 모델도 쓰지 않음."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

import pytest

HERE = Path(__file__).parent
LYRICS = "[Intro]\n\n[Verse 1]\n카운트다운 세다 졸아서\n종소리 놓치고 벌써 새해\n\n[Chorus]\n이 맛이 새해의 기쁨\n떡국 한 그릇 비우고"


class Comfy:
    """받은 작업표를 모으고, 곧바로 끝난 것으로 답함. others: 남이 맡긴 작업 수. refuse: 다음 작업을 이 글로 거절. fail: 다음 작업이 도중에 실패."""

    def __init__(self):
        self.graphs, self.uploads, self.freed, self.others, self.refuse, self.fail, self.argv = [], 0, 0, 0, None, None, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _say(self, code, body):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/queue":
                    return self._say(200, {"queue_running": [[0, "other"]] * outer.others, "queue_pending": []})
                if self.path == "/system_stats":
                    return self._say(200, {"system": {"argv": outer.argv}})
                if self.path.startswith("/history/"):
                    ident = self.path.rpartition("/")[2]
                    if outer.fail:
                        status = {"status_str": "error", "messages": [["execution_error", {"node_type": "KSampler", "exception_message": outer.fail}]]}
                        outer.fail = None
                        return self._say(200, {ident: {"status": status, "outputs": {}}})
                    return self._say(200, {ident: {"status": {"status_str": "success", "completed": True}, "outputs": {"10": {"audio": [{"filename": f"{ident}.flac", "subfolder": "", "type": "output"}]}}}})
                self._say(200, self.path.encode())

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/prompt":
                    if outer.refuse:
                        answer, outer.refuse = outer.refuse, None
                        return self._say(400, answer)
                    outer.graphs.append(json.loads(body)["prompt"])
                    return self._say(200, {"prompt_id": f"p{len(outer.graphs)}"})
                outer.uploads += self.path == "/upload/image"
                outer.freed += self.path == "/free"
                self._say(200, {})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


class Ears:
    """노래마다 얼마나 틀리게 불렀는지 정해 두면 그대로 답함. 아니면 0.5."""

    def __init__(self):
        self.wrong, self.clear, self.asked = {}, {}, []

    def __call__(self, ctx, what, asked, work, timeout_s=0):
        work.mkdir(parents=True, exist_ok=True)
        self.asked.append((what, asked))
        names = [Path(one).name for one in asked.get("files", [])]
        if what == "takes":
            return {name: {"wrong": self.wrong.get(name, 0.5), "missing": ["떡국"], "text": "", "no_voice": self.wrong.get(name) is None, "detail": {"words": [{"text": name, "start": 1, "end": 2}]}} for name in names}
        if what == "lines_clear":
            return {name: self.clear.get(name, [0.1, 0.1]) for name in names}
        return {"lines": [{"text": "이 맛이 새해의 기쁨", "start": 23.891, "end": 27.5, "heard": True}, {"text": "떡국 한 그릇 비우고", "start": 27.6, "end": 30.0, "heard": False}]}


@pytest.fixture
def studio(noda, monkeypatch):
    """노래 묶음을 쓸 수 있는 임시 NoDA: studio.comfy, studio.ears, studio.made(소리를 바꾼 부름들)."""
    from common import node, packs
    for name in ("comfy", "song"):
        noda.use_pack(HERE.parent / name)
    comfy, ears, made = Comfy(), Ears(), []
    noda.override(**{"packs.comfy.url": comfy.url, "packs.song.media_python": sys.executable, "packs.song.ffmpeg": sys.executable})
    real = packs.mount

    def mount():
        real()
        from noda_packs.comfy import api
        from noda_packs.song import tools
        monkeypatch.setattr(api, "LOOK_S", 0)
        monkeypatch.setattr(tools, "ears", ears)

        def to_audio(ctx, source, target, *more):
            made.append((source.name, target.name))
            target.write_bytes(source.read_bytes())
        monkeypatch.setattr(tools, "to_audio", to_audio)
    monkeypatch.setattr(packs, "mount", mount)

    real_load = node.load

    def load(name, folder):
        found = real_load(name, folder)
        if name == "song/polish":
            type(found)._master = staticmethod(lambda ctx, params, source, target: (made.append((source.name, "master")), target.write_bytes(source.read_bytes())))
        return found
    monkeypatch.setattr(node, "load", load)
    noda.comfy, noda.ears, noda.made = comfy, ears, made
    yield noda
    comfy.server.shutdown()
    comfy.server.server_close()
