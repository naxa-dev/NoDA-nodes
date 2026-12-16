"""그림 묶음의 시험: 가짜 ComfyUI(127.0.0.1)와 가짜 눈. GPU도 진짜 모델도 쓰지 않음."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

import pytest

HERE = Path(__file__).parent


class Comfy:
    """받은 작업표를 모으고, 곧바로 끝난 것으로 답함. stop_at: 이 번째 작업이 실패."""

    def __init__(self):
        self.graphs, self.uploads, self.stop_at = [], 0, None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _say(self, body):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/queue":
                    return self._say({"queue_running": [], "queue_pending": []})
                if self.path.startswith("/history/"):
                    ident = self.path.rpartition("/")[2]
                    if ident == f"p{outer.stop_at}":
                        return self._say({ident: {"status": {"status_str": "error", "messages": []}, "outputs": {}}})
                    return self._say({ident: {"status": {"status_str": "success", "completed": True}, "outputs": {"10": {"images": [{"filename": f"{ident}.png", "subfolder": "", "type": "output"}]}}}})
                self._say(self.path.encode())

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/prompt":
                    outer.graphs.append(json.loads(body)["prompt"])
                    return self._say({"prompt_id": f"p{len(outer.graphs)}"})
                outer.uploads += self.path == "/upload/image"
                self._say({})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def texts(self):
        return [one["5"]["inputs"]["text"] for one in self.graphs]


@pytest.fixture
def studio(noda, monkeypatch):
    """그림 묶음을 쓸 수 있는 임시 NoDA. studio.seen: 볼 때마다 하나씩 꺼내는 {번호: 걸린 것}."""
    from common import packs
    for name in ("comfy", "picture"):
        noda.use_pack(HERE.parent / name)
    comfy, seen = Comfy(), []
    noda.override(**{"packs.comfy.url": comfy.url, "packs.picture.media_python": sys.executable})
    real = packs.mount

    def mount():
        real()
        from noda_packs.comfy import api
        from noda_packs.picture import tools
        monkeypatch.setattr(api, "LOOK_S", 0)

        def look(ctx, asked, work):
            for folder in asked["sheets"]:
                Path(folder).mkdir(parents=True, exist_ok=True)
                (Path(folder) / "1.jpg").write_bytes(b"sheet")
            noda.shown.append([name for name, _ in list(asked["sheets"].values())[1]])
            now = seen.pop(0) if seen else {}
            return {number: {"letters": [], "faces": []} | now.get(number, {}) for number in asked["files"]}
        monkeypatch.setattr(tools, "look", look)
    monkeypatch.setattr(packs, "mount", mount)
    noda.comfy, noda.seen, noda.shown = comfy, seen, []
    yield noda
    comfy.server.shutdown()
    comfy.server.server_close()
