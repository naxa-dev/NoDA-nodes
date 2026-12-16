"""가사 시각 맞추기: 줄마다 언제 시작하고 끝나는지. 자막(srt)도 남김."""
import json

from noda_packs.comfy import api
from noda_packs.song import tools

from common.node import Node, Result


class LineTimes(Node):
    title = "가사 시각 맞추기"
    about = ("가사나 대본의 줄마다 소리에서 언제 나오는지 찾아 자막 파일로 남깁니다. 쇼츠에 쓸 부분만 고를 수도 있습니다. 잘 안 들린 줄은 앞뒤 줄 사이로 어림하고 표시해 둡니다.")
    links = ["comfy"]  # GPU를 같이 쓰지 않게 비움
    params = {
        "sections": {"type": "list", "title": "쓸 부분", "default": [], "help": "가사의 [ ] 이름을 차례로. 예: Verse 1, Chorus. 처음 나오는 것부터. 비우면 전부"},
        "exact": {"type": "bool", "title": "시작을 또렷하게", "default": True, "help": "줄마다 여러 번 들어 시작을 맞춤. 끄면 빠르지만 조금 늦거나 이를 수 있음"},
        "language": {"type": "str", "title": "부르는 말", "default": "ko", "help": "ko, en, ja처럼 두 글자"},
    }
    needs = ["file:song/final.wav", "file:song/words.json", "lyrics"]
    gives = ["lines", "file:song/lines.json", "file:song/lines.srt"]

    def run(self, job, ctx, params):
        try:
            if params["exact"]:
                if wait := api.rest(ctx, must=False):
                    return wait
                api.free(keep=True)
            lines = tools.ears(ctx, "lines", {"file": str(job.path("song/final.wav")), "words": str(job.path("song/words.json")), "lyrics": str(job.data["lyrics"]),
                                              "sections": params["sections"], "exact": params["exact"], "language": params["language"]}, job.path("song/listen"))["lines"]
        except (tools.SongError, api.ComfyError) as exc:
            return Result("fail", str(exc))
        if not lines:
            return Result("fail", f"가사에서 쓸 줄이 없음: {', '.join(params['sections']) or '가사가 비어 있음'}")
        job.path("song/lines.json").write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")
        job.path("song/lines.srt").write_text("\n".join(f"{number}\n{_clock(one['start'])} --> {_clock(one['end'])}\n{one['text']}\n" for number, one in enumerate(lines, 1)), encoding="utf-8")
        guessed = sum(not one["heard"] for one in lines)
        return Result("ok", f"{len(lines)}줄" + (f", 그 가운데 {guessed}줄은 어림" if guessed else ""), data={"lines": lines})


def _clock(seconds: float) -> str:
    count = max(0, round(seconds * 1000))
    return f"{count // 3600000:02d}:{count // 60000 % 60:02d}:{count // 1000 % 60:02d},{count % 1000:03d}"
