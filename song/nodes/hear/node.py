"""노래 듣고 고르기: 받아써서 가사와 견주고, 가장 또렷한 것을 고름. 내레이션처럼 정해진 글을 읽은 소리에도 씀."""
import shutil

from noda_packs.comfy import api
from noda_packs.song import tools

from common.node import Node, Result


class Hear(Node):
    title = "노래 듣고 고르기"
    about = ("후보를 하나씩 받아써서 가사와 얼마나 맞는지 재고, 가장 또렷한 것을 고릅니다. 기준에 못 미치면 불합격으로 남겨, 뒤의 '다시 하기'가 더 만들게 합니다. 정해진 글을 읽은 "
             "목소리(내레이션)를 검사하는 데도 씁니다. 이 PC의 Whisper로 들어 돈은 들지 않습니다.")
    links = ["comfy"]  # 듣는 것은 Whisper. ComfyUI가 켜져 있으면 GPU를 같이 쓰지 않게 비움
    params = {
        "good": {"type": "float", "title": "바로 합격", "min": 0, "default": 0.1, "help": "가사와 다른 글자의 비율이 이보다 작으면 더 만들지 않음. 0.1은 열 글자에 하나"},
        "enough": {"type": "int", "title": "몇 곡 들으면 그중에서", "min": 1, "default": 4, "help": "이만큼 들었으면 '그래도 되는 정도' 안에서 가장 나은 것으로 합격"},
        "most": {"type": "float", "title": "그래도 되는 정도", "min": 0, "default": 0.35, "help": "다른 글자가 이보다 많으면 불합격"},
        "language": {"type": "str", "title": "부르는 말", "default": "ko", "help": "ko, en, ja처럼 두 글자"},
    }
    needs = ["file:songs", "lyrics"]
    gives = ["file:song/picked.flac", "file:song/words.json", "song.verdict", "song.items", "song.heard", "song.picked", "song.hard", "song.score", "file:song/listen.mp3"]

    def run(self, job, ctx, params):
        try:
            return self._run(job, ctx, params)
        except (tools.SongError, api.ComfyError) as exc:
            return Result("fail", str(exc))

    @staticmethod
    def _run(job, ctx, params):
        place = job.path("songs")
        files = sorted(one for one in ([place] if place.is_file() else place.iterdir()) if one.suffix.lower() in (".flac", ".wav", ".mp3", ".m4a", ".ogg"))
        if not files:
            return Result("fail", "들을 노래가 없음")
        work, kept = job.path("song/listen"), dict(job.data.get("song.all") or {})
        stamp = lambda one: f"{one.stat().st_size}:{one.stat().st_mtime_ns}"  # 이름이 같아도 새로 만든 것은 다시 들음
        fresh = [one for one in files if kept.get(one.name, {}).get("stamp") != stamp(one)]
        if fresh:
            if wait := api.rest(ctx, must=False):
                return wait
            api.free(keep=True)  # Whisper가 쓸 자리
            found = tools.ears(ctx, "takes", {"files": [str(one) for one in fresh], "lyrics": str(job.data["lyrics"]), "language": params["language"], "good": params["good"]}, work)
            for one in fresh:
                words = found[one.name].pop("detail")
                (work / f"{one.stem}.words.json").write_text(tools.json.dumps(words, ensure_ascii=False), encoding="utf-8")
                kept[one.name] = found[one.name] | {"stamp": stamp(one)}
        kept = {one.name: kept[one.name] for one in files}
        rank = sorted(files, key=lambda one: (kept[one.name]["no_voice"], kept[one.name]["wrong"]))
        best, seen = rank[0], kept[rank[0].name]
        passed = not seen["no_voice"] and (seen["wrong"] <= params["good"] or len(files) >= params["enough"] and seen["wrong"] <= params["most"])
        target = job.path("song/picked.flac")
        target.parent.mkdir(parents=True, exist_ok=True)
        if best.suffix.lower() == ".flac":
            shutil.copy2(best, target)
        else:
            tools.to_audio(ctx, best, target)
        shutil.copy2(work / f"{best.stem}.words.json", job.path("song/words.json"))
        tools.to_audio(ctx, target, job.path("song/listen.mp3"), "-c:a", "libmp3lame", "-b:a", "256k")  # 텔레그램에서 바로 재생됨
        lost = f". 안 들린 말: {', '.join(seen['missing'][:8])}" if seen["missing"] else ""
        told = f"{best.name}: 가사와 {100 * (1 - seen['wrong']):.0f}% 맞음{lost}" if not seen["no_voice"] else f"{best.name}: 노래하는 목소리가 들리지 않음"
        heard = [set(one["missing"]) for one in kept.values() if not one["no_voice"]]
        hard = sorted({word for one in heard for word in one}, key=lambda word: (-sum(word in one for one in heard), word))
        return Result("ok", f"{'합격' if passed else '불합격'}. {told}", data={
            "song.verdict": "PASS" if passed else "FAIL", "song.heard": told, "song.score": f"{100 * (1 - seen['wrong']):.0f}%", "song.picked": best.name, "song.all": kept,
            "song.hard": f"이 가사로 노래 {len(files)}곡을 만들었지만 가장 나은 것도 가사와 {100 * (1 - seen['wrong']):.0f}%만 맞았습니다. 잘 안 들린 말(자주 안 들린 것부터): {', '.join(hard[:12]) or '없음'}. "
                         f"이 말이 든 줄을 받침이 적고 소리 내기 쉬운 말로 바꾸고, 나머지 줄과 순서는 그대로 두세요.\n\n지난 가사:\n{job.data['lyrics']}",
            "song.items": [] if passed else [{"what": best.name, "problem": told.partition(": ")[2], "fix": "다른 번호로 더 만들거나, 분위기 글에서 목소리를 앞에 적기"}]})
