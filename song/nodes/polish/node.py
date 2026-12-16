"""노래 다듬기: 빠른 모델로 한 번 더 만들어 쇳소리를 걷고, 잃은 줄이 없는지 듣고, 소리 크기를 맞춤."""
from noda_packs.comfy import api
from noda_packs.song import tools

from common.node import Node, Result


class Polish(Node):
    title = "노래 다듬기"
    about = ("고른 노래를 빠른 모델로 한 번 더 지나가게 해 쇳소리를 걷고, 그러다 가사가 흐려진 줄이 있으면 약하게 다시 합니다. 그다음 거슬리는 소리를 깎고 크기를 맞춥니다. "
             "'한 번 더 만들기'를 끄면 어떤 소리 파일이든 크기와 쇳소리만 다듬습니다.")
    links = ["comfy"]  # 한 번 더 만들 때만 씀
    params = {
        "again": {"type": "bool", "title": "한 번 더 만들기", "default": True, "help": "끄면 GPU를 쓰지 않고 소리만 다듬음"},
        "model": {"type": "str", "title": "다듬는 모델", "default": "turbo", "help": "묶음 설정 models의 이름"},
        "strength": {"type": "float", "title": "다듬는 세기", "min": 0, "default": 0.6, "help": "0에서 1. 클수록 깨끗하지만 원래 노래에서 멀어짐"},
        "lighter": {"type": "list", "title": "흐려지면 이 세기로", "default": [0.45, 0.3], "help": "차례로 해 보고, 다 안 되면 원래 노래를 씀"},
        "sections": {"type": "list", "title": "들어 볼 부분", "default": [], "help": "가사의 [ ] 이름. 예: Verse 1, Chorus. 비우면 전부(줄이 많으면 오래 걸림)"},
        "line_rise": {"type": "float", "title": "한 줄이 흐려져도 되는 정도", "min": 0, "default": 0.5, "help": "다듬기 전보다 다른 글자가 이만큼 넘게 늘면 흐려진 것"},
        "mean_rise": {"type": "float", "title": "전체가 흐려져도 되는 정도", "min": 0, "default": 0.15, "help": "모든 줄의 평균"},
        "loudness": {"type": "float", "title": "소리 크기(LUFS)", "default": -14.0, "help": "유튜브는 -14"},
        "side_cut_db": {"type": "float", "title": "양옆 소리 줄이기(dB)", "default": -6.0, "help": "0이면 그대로"},
        "ring_cut": {"type": "bool", "title": "쇳소리 깎기", "default": True, "help": "AI 노래에 늘 깔리는 가는 소리를 찾아 깎음"},
        "language": {"type": "str", "title": "부르는 말", "default": "ko", "help": "ko, en, ja처럼 두 글자"},
    }
    needs = ["file:song/picked.flac", "songs.made", "song.picked", "lyrics", "file:song/words.json"]
    gives = ["file:song/final.wav", "file:song/final.mp3", "{step}.used"]

    def reads(self, step, params):
        return super().reads(step, params) if params.get("again", True) else ["file:song/picked.flac"]

    def check(self, step, later, flow_gives):
        params = step["params"]
        wrong = [f"세기는 0과 1 사이여야 함: {one}" for one in (params.get("strength", 0.6), *(params.get("lighter") or [])) if not isinstance(_number(one), float) or not 0 < _number(one) < 1]
        try:
            tools.model(params.get("model", "turbo"))
        except tools.SongError as exc:
            wrong.append(str(exc))
        return wrong if params.get("again", True) else [], []

    def run(self, job, ctx, params):
        try:
            used = "그대로"
            source = job.path("song/picked.flac")
            if params["again"]:
                source, used = self._again(job, ctx, params, source)
                if isinstance(source, Result):
                    return source
            final = job.path("song/final.wav")
            final.parent.mkdir(parents=True, exist_ok=True)
            self._master(ctx, params, source, final)
            tools.to_audio(ctx, final, job.path("song/final.mp3"), "-c:a", "libmp3lame", "-b:a", "320k")
        except (tools.SongError, api.ComfyError) as exc:
            return Result("fail", str(exc))
        return Result("ok", f"다듬은 세기: {used}", data={f"{ctx.step}.used": used})

    @staticmethod
    def _again(job, ctx, params, picked):
        """(쓸 소리, 세기) 또는 (기다리라는 결과, "")."""
        song = next((one for one in job.data["songs.made"] if one["file"].rpartition("/")[2] == job.data["song.picked"]), None)
        if song is None:
            raise tools.SongError("고른 노래를 어떻게 만들었는지 모름: '노래 만들기'가 만든 노래만 한 번 더 만들 수 있음")
        model, work = tools.model(params["model"]), job.path("song/polish")
        about = {"lyrics": str(job.data["lyrics"]), "language": params["language"], "words": str(job.path("song/words.json")), "sections": params["sections"]}
        clear = ctx.memory.setdefault("clear", {})
        made = {strength: work / f"s{song['seed']}_{round(strength * 100)}.flac" for strength in map(_number, (params["strength"], *params["lighter"]))}
        for strength, path in made.items():
            if not path.is_file():
                if wait := api.rest(ctx):
                    return wait, ""
                api.upload(picked, f"noda_{job.id}_{song['seed']}.flac")
                order = tools.graph(song, audio_of=model, start=f"noda_{job.id}_{song['seed']}.flac", denoise=strength)
                if api.remembers():  # 만들 때의 작곡을 이어 씀. 그 사이 ComfyUI를 껐다 켰으면 여기서 다시 함
                    api.run(tools.composed(order), {})
                api.run(order, {tools.SAVED: path}, say=lambda line: ctx.log.info("다듬기: %s", line))
            lost = [one for one in (picked, path) if str(one.name) not in clear]
            if lost:
                if wait := api.rest(ctx):
                    return wait, ""
                api.free(keep=True)  # 세기만 바꿔 또 할 수 있음
                clear |= tools.ears(ctx, "lines_clear", about | {"files": [str(one) for one in lost]}, work)
            rise = [after - before for before, after in zip(clear[picked.name], clear[path.name])]
            if not rise or max(rise) <= params["line_rise"] and sum(rise) / len(rise) <= params["mean_rise"]:
                return path, f"{strength:g}"
            ctx.log.info("세기 %g에서 흐려진 줄이 있음", strength)
        return picked, "원래 노래(다듬으면 가사가 흐려짐)"

    @staticmethod
    def _master(ctx, params, source, target):
        order = {"loudness": params["loudness"], "side_cut_db": params["side_cut_db"], "ring_cut": params["ring_cut"]}
        ran = ctx.run_code(["media_python", "-s", str(tools.MEDIA / "master.py"), str(source), str(target), tools.json.dumps(order)], timeout_s=900)
        if not ran.ok or not target.is_file():
            raise tools.SongError("소리를 다듬지 못함: " + " / ".join(ran.tail[-3:]))


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
