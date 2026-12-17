"""영상 만들기: 그림을 줄마다의 시각에 놓고, 움직임·넘기기·자막·제목을 입혀 소리와 합침. 표지도 남김."""
import shutil

from noda_packs.video import tools

from common import packs
from common.node import Node, Result, fill, keys_in

FILLED = ("title", "sub", "cover_title", "kicker", "opening_tag", "opening", "ending")  # {앞 노드.이름}을 쓸 수 있는 글


class Make(Node):
    title = "영상 만들기"
    about = ("그림과 노래(또는 목소리)와 줄마다의 시각으로 영상과 표지를 만듭니다. 그림에 적힌 이름이 가사 줄(또는 줄 번호)이면 그 줄이 나올 때 보이고, 없으면 고르게 놓습니다. 그림마다 천천히 움직이고, 소리가 커지는 곳은 세게 "
             "넘어갑니다. 움직임은 편마다 다르게 고릅니다. 한 그림이 너무 오래 보이면 같은 그림을 가까이에서 한 번 더 보입니다. '표지'라고 적힌 그림은 표지와 끝 장면에 씁니다. 이 PC에서 만들며 돈은 들지 않고 그래픽카드도 쓰지 않습니다.")
    params = {
        "shape": {"type": "str", "title": "화면", "choices": ["세로", "가로", "네모"], "default": "세로", "help": "세로는 쇼츠와 릴스(1080x1920), 가로는 긴 영상(1920x1080), 네모는 1080x1080"},
        "title": {"type": "str", "title": "제목", "default": "", "help": "재생 막대와 표지에 들어감. 앞 노드가 쓴 것은 {words.제목}처럼"},
        "sub": {"type": "str", "title": "제목 아래 작은 글", "default": "", "help": "재생 막대의 둘째 줄. 예: 채널 이름, {genre.장르}"},
        "cover_title": {"type": "str", "title": "표지 글", "default": "", "help": "비우면 제목"},
        "kicker": {"type": "str", "title": "표지의 작은 꼬리표", "default": "", "help": "표지 글 위에 작게"},
        "opening_tag": {"type": "str", "title": "첫 카드의 꼬리표", "default": "", "help": "예: 오늘의 주제"},
        "opening": {"type": "str", "title": "첫 카드의 글", "long": True, "default": "", "help": "처음 몇 초 동안 튀어나오는 카드. 첫 줄이 가장 큼. 비우면 카드 없음"},
        "opening_seconds": {"type": "float", "title": "첫 카드를 보일 시간(초)", "min": 0, "default": 2.6},
        "ending": {"type": "str", "title": "마무리 글", "long": True, "default": "", "help": "끝에 보일 글. *별표로 감싼* 줄은 크고 노랗게. 비우면 마무리 없음"},
        "ending_seconds": {"type": "float", "title": "마무리를 보일 시간(초)", "min": 0, "default": 3.5},
        "motion": {"type": "str", "title": "움직임", "choices": ["lively", "calm", "still"], "default": "lively", "help": "활발하게: 여러 가지로 넘어감 · 잔잔하게: 천천히 · 멈춤: 움직이지 않음"},
        "longest": {"type": "float", "title": "한 그림을 가장 길게(초)", "min": 1, "default": 3.0, "help": "이보다 길면 같은 그림을 가까이에서 한 번 더"},
        "caption": {"type": "bool", "title": "자막", "default": True},
        "caption_at": {"type": "int", "title": "자막 높이(위에서 %)", "min": 5, "default": 66, "help": "쇼츠는 아래 1/4이 단추와 설명에 가려짐. 가로 영상은 84쯤"},
        "bar": {"type": "bool", "title": "재생 막대", "default": True, "help": "위쪽에 제목과 진행을 보임"},
        "lead": {"type": "float", "title": "첫 줄 앞의 여유(초)", "min": 0, "default": 0.1, "help": "쇼츠는 첫 낱말에서 바로 시작하는 것이 좋음"},
        "seed": {"type": "int", "title": "시작 번호", "default": 0, "help": "같은 번호면 같은 움직임. 0이면 편마다 다르게"},
    }
    needs = ["file:pictures", "pictures.made", "file:song/final.wav", "lines"]
    gives = ["file:video/final.mp4", "file:video/cover.jpg", "video.made"]

    def reads(self, step, params):
        return list(dict.fromkeys([*super().reads(step, params), *(name for key in FILLED for name in keys_in(str(params.get(key) or "")))]))

    def run(self, job, ctx, params):
        lines = [{"text": str(one["text"]), "start": float(one["start"]), "end": float(one["end"]), "sung": one.get("words")} for one in job.data["lines"]]
        if not lines:
            return Result("fail", "쓸 줄이 없음: 줄마다의 시각이 비어 있습니다")
        text = {key: fill(params[key], job.data).strip() for key in FILLED}
        rows = lambda key: [one.strip() for one in text[key].splitlines() if one.strip()]
        out, work = job.path("video/final.mp4"), job.path("video/work")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        start, card = round(max(0.0, lines[0]["start"] - params["lead"]), 3), round(lines[-1]["end"] + .4, 3)
        ending = rows("ending") if params["ending_seconds"] else []
        cover_s = 1.1 if text["title"] or text["cover_title"] else 0.0
        end = round(card + max(cover_s, .6) + (params["ending_seconds"] if ending else 0), 3)
        seed = params["seed"] or (job.data.get("video.made") or {"seed": job.id * 7919})["seed"] + 1  # 되돌아와 다시 만들면 다른 움직임
        width, height = tools.SIZES[params["shape"]]
        try:
            scenes, cover = tools.split(job.data["pictures.made"])
            shots = tools.shots([one | {"file": str(job.path(one["file"]))} for one in scenes], lines, start, card, params["longest"])
            tools.run(ctx, "render", {
                "width": width, "height": height, "fps": tools.own("fps"), "workers": tools.own("workers"), "ffmpeg": tools.program("ffmpeg"), "work": str(work), "out": str(out),
                "start": start, "card": card, "end": end, "cover_seconds": max(cover_s, .6), "shots": shots, "lines": lines, "sound": str(job.path("song/final.wav")), "motion": params["motion"],
                "seed": seed, "title": text["title"], "sub": text["sub"], "cover_title": text["cover_title"] or text["title"], "kicker": text["kicker"],
                "cover_art": str(job.path(cover["file"])), "cover": str(job.path("video/cover.jpg")), "opening_tag": text["opening_tag"], "opening": rows("opening") if params["opening_seconds"] else [],
                "opening_seconds": params["opening_seconds"], "ending": ending, "caption": params["caption"], "caption_at": params["caption_at"], "bar": params["bar"] and bool(text["title"])}, work)
        except (tools.VideoError, packs.PackError) as exc:
            return Result("fail", str(exc))
        if not out.is_file():
            return Result("fail", "영상 파일이 만들어지지 않음")
        again = sum(one["again"] for one in shots)
        made = {"seed": seed, "start": start, "end": end, "shape": params["shape"], "longest": round(max(one["until"] - one["at"] for one in shots), 2), "pictures": len(scenes), "again": again}
        return Result("ok", f"{end - start:.0f}초, 그림 {len(scenes)}장" + (f", {again}번은 가까이에서 한 번 더" if again else ""), data={"video.made": made})
