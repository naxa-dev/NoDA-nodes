"""노래 만들기: 가사와 분위기 글로 이 PC의 ACE-Step이 노래 후보를 만듦."""
from noda_packs.comfy import api
from noda_packs.song import tools

from common.node import Node, Result


class Make(Node):
    title = "노래 만들기"
    about = ("가사와 분위기를 적은 글로 노래 후보를 몇 곡 만듭니다. 이 PC의 ComfyUI로 만들어 돈은 들지 않고, 3분짜리 한 곡에 4분쯤 걸립니다. 뒤에 '노래 듣고 고르기'와 '다시 하기'를 두면, "
             "잘 부른 곡이 없을 때만 몇 곡 더 만듭니다. 가사 없이 연주만 만들 수도 있습니다.")
    uses = ["comfy"]
    params = {
        "takes": {"type": "int", "title": "한 번에 몇 곡", "min": 1, "default": 2, "help": "되돌아오면 이만큼 더 만듦"},
        "bpm": {"type": "str", "title": "빠르기(BPM)", "default": "110", "help": "수를 적거나 {기획.빠르기}처럼 앞 노드가 쓴 것의 이름. 글 속의 첫 수를 쓰고, 126~140이면 가운데"},
        "key": {"type": "str", "title": "조", "default": "C major", "help": "예: A minor. {이름}도 됨"},
        "seconds": {"type": "str", "title": "길이(초)", "default": "180", "help": "수나 {이름}. 10초에서 600초"},
        "instrumental": {"type": "bool", "title": "연주만", "default": False, "help": "켜면 가사를 받지 않음: 배경음악"},
        "language": {"type": "str", "title": "부르는 말", "default": "ko", "help": "ko, en, ja처럼 두 글자"},
        "model": {"type": "str", "title": "모델", "default": "sft", "help": "묶음 설정 models의 이름. sft: 감정이 좋음 · turbo: 빠름"},
        "caption": {"type": "str", "title": "분위기 글 짜기", "default": "", "help": "앞 노드들이 고른 것을 모아 분위기 글을 만듦. 예: {genre.분위기}, {voice.글}, catchy chorus. 비우면 앞 노드가 쓴 분위기 글을 그대로 씀"},
        "style_more": {"type": "str", "title": "늘 붙일 분위기", "default": "", "help": "모든 곡의 분위기 글 뒤에 붙음. 예: clear Korean pronunciation, vocal-forward mix"},
        "temperature": {"type": "float", "title": "변화의 크기", "min": 0, "default": 0.85, "help": "클수록 후보끼리 많이 다름"},
        "seed": {"type": "int", "title": "시작 번호", "default": 0, "help": "같은 번호면 같은 노래. 0이면 편마다 다르게"},
    }
    needs = ["lyrics", "caption"]
    gives = ["file:songs", "songs.made"]

    def reads(self, step, params):
        own = [one for one in super().reads(step, params) if not (params.get("instrumental") and one == "lyrics" or params.get("caption") and one == "caption")]
        return list(dict.fromkeys([*own, *(name for key in ("bpm", "key", "seconds", "caption") for name in tools.asked(params.get(key)))]))

    def check(self, step, later, flow_gives):
        try:
            tools.model(step["params"].get("model", "sft"))
        except tools.SongError as exc:
            return [str(exc)], []
        return [], []

    def run(self, job, ctx, params):
        try:
            return self._run(job, ctx, params)
        except (tools.SongError, api.ComfyError) as exc:
            return Result("fail", str(exc))

    @staticmethod
    def _run(job, ctx, params):
        had, lyrics = job.data.get("songs.made") or [], "[Instrumental]" if params["instrumental"] else str(job.data["lyrics"]).strip()
        # 잘 부른 곡이 있는데 돌아옴: 사람이 그 노래가 마음에 안 든 것. 가사가 바뀜: 앞의 곡은 다른 노래. 둘 다 앞의 것은 후보에서 뺌
        if had and (job.data.get("song.verdict") == "PASS" or had[-1]["lyrics"] != lyrics):
            old = job.path("songs_before")
            old.mkdir(exist_ok=True)
            for one in had:
                if (path := job.path(one["file"])).is_file():
                    path.replace(old / path.name)
            had, first = [], max(one["seed"] for one in had) + 1
        else:
            first = max((one["seed"] for one in had), default=(params["seed"] or job.id * 100 + 1) - 1) + 1
        model = tools.model(params["model"])
        song = {"caption": ", ".join(part.strip().rstrip(",") for part in (tools.fill(params["caption"], job.data) if params["caption"] else str(job.data["caption"]), params["style_more"]) if part.strip()),
                "lyrics": lyrics, "language": params["language"],
                "bpm": int(tools.number(params["bpm"], job.data, "빠르기", 30, 300)), "key": tools.fill(params["key"], job.data).strip() or "C major",
                "seconds": tools.number(params["seconds"], job.data, "길이", 10, 600), "temperature": params["temperature"], "top_p": model["top_p"]}
        if not song["lyrics"]:
            return Result("fail", "가사가 비어 있음")
        made, seeds = list(had), range(first, first + params["takes"])
        left = [seed for seed in seeds if not job.path(f"songs/s{seed}.flac").is_file()]  # 끊겼다 다시 돌 때 만든 것은 그대로
        if len(left) > 1:
            if wait := api.rest(ctx):
                return wait
            for seed in left if api.remembers() else ():
                ctx.log.info("노래 %s: 작곡하는 중", seed)
                api.run(tools.composed(tools.graph(song | {"seed": seed}, audio_of=model)), {})
        for seed in seeds:
            name = f"songs/s{seed}.flac"
            if seed in left:
                if wait := api.rest(ctx):
                    return wait
                spent = api.run(tools.graph(song | {"seed": seed}, audio_of=model), {tools.SAVED: job.path(name)}, say=lambda line: ctx.log.info("노래 %s: %s", seed, line))
                ctx.log.info("노래 %s: %.0f초 걸림", seed, spent)
            made.append(song | {"file": name, "seed": seed})
        return Result("ok", f"노래 {params['takes']}곡을 만듦. 후보 {len(made)}곡", data={"songs.made": made})
