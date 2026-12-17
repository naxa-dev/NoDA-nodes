"""영상 묶음의 시험: 가짜 영상 프로그램. ffmpeg도 그림 그리기도 돌리지 않음."""
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).parent
LINES = [{"text": "떡국 한 그릇", "start": 10.0, "end": 12.0, "heard": True}, {"text": "비우고 일어나", "start": 13.0, "end": 15.0, "heard": True}, {"text": "새해가 왔네", "start": 16.0, "end": 20.0, "heard": True}]


@pytest.fixture
def cinema(noda, monkeypatch):
    """영상 묶음을 쓸 수 있는 임시 NoDA. cinema.asked: 시킨 것들, cinema.found: 검사가 잰 것."""
    from common import packs
    noda.use_pack(HERE)
    noda.override(**{"packs.video.media_python": sys.executable, "packs.video.ffmpeg": sys.executable, "packs.video.ffprobe": sys.executable})
    noda.asked, noda.found = [], {"width": 1080, "height": 1920, "seconds": 15.1, "bytes": 9_000_000, "has_sound": True, "loud": -14.1, "late": 0.01, "black": []}
    real = packs.mount

    def mount():
        real()
        from noda_packs.video import tools

        def run(ctx, name, asked, work, answer=None, timeout_s=0):
            json.dumps(asked)  # 파일로 건네는 것이라 JSON이 되어야 함
            noda.asked.append((name, asked))
            if name == "render":
                for path in (asked["out"], asked["cover"]):
                    Path(path).write_bytes(b"x")
                return None
            Path(asked["sheets"]).mkdir(parents=True)
            (Path(asked["sheets"]) / "1.jpg").write_bytes(b"x")
            return noda.found
        monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(packs, "mount", mount)

    def flow(name, *steps, labels=("1", "1", "2", "3", "표지"), lines=LINES):
        made = [{"no": k, "label": label, "file": f"pictures/{k}.png"} for k, label in enumerate(labels, 1)]
        return noda.flow(name, {"id": "05_got", "node": "give", "params": {"data": {"lines": lines, "pictures.made": made, "words.제목": "떡국 먹고 한 살"}, "files": {"song/final.wav": "소리", **{one["file"]: "그림" for one in made}}}}, *steps)
    noda.film = flow
    return noda
