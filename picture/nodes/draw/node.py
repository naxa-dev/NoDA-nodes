"""그림 그리기: 장면 글마다 한 장. 주인공을 먼저 한 장 그려 두고, 장면마다 그 그림을 보며 같은 사람으로 그림."""
import json

from noda_packs.comfy import api
from noda_packs.picture import tools

from common.node import Node, Result, fill, keys_in

FIXED = {"type": "object", "additionalProperties": False, "required": ["hero", "style", "scenes"], "properties": {
    "hero": {"type": "string", "description": "주인공의 생김새나 늘 입는 옷을 바꾸라고 했을 때만, 고친 주인공 글 전체. 아니면 빈 글"},
    "style": {"type": "string", "description": "그림체를 바꾸라고 했을 때만, 새 그림체 글 전체. 아니면 빈 글"},
    "scenes": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["no", "scene"], "properties": {"no": {"type": "integer"}, "scene": {"type": "string"}}}}}}
CHANGED = "changed"  # drawn.json에서 고쳐 달라고 해 바뀐 주인공과 그림체


class Draw(Node):
    title = "그림 그리기"
    about = ("장면을 적은 글마다 그림을 한 장씩 그립니다. 주인공을 먼저 한 장 그려 두고 장면마다 그 그림을 보며 그려서, 얼굴과 머리와 옷이 이어집니다. 이 PC의 ComfyUI로 그려 돈은 들지 않고, 한 장에 16초쯤 "
             "걸립니다. 되돌아오면 고칠 점이 가리키는 장면만 다시 그리고 나머지는 그대로 둡니다. 사람이 '3번은 눈 오게', '주인공 머리를 단발로', '그림체를 수채화로'처럼 적어 돌려보내도 됩니다.")
    uses = ["comfy"]
    role = "worker"  # 고칠 점이 말로 왔을 때만 부름
    params = {
        "style": {"type": "str", "title": "그림체", "default": "", "help": "영어로. 모든 그림에 붙음. {style.글}처럼 앞 노드가 고른 것도 됨"},
        "hero": {"type": "str", "title": "주인공", "default": "", "help": "영어로 나이, 머리, 옷. {write.주인공}도 됨. 장면 글의 HERO 자리에 이 사람이 들어감. 비우면 장면마다 따로 그림"},
        "more": {"type": "str", "title": "늘 붙일 말", "default": "No text, no letters, no numbers, no signs, no logos, no watermark", "help": "모든 그림 글 뒤에 붙음"},
        "width": {"type": "int", "title": "너비", "min": 256, "default": 1088, "help": "16의 배수. 세로 쇼츠 1088, 가로 영상 1920"},
        "height": {"type": "int", "title": "높이", "min": 256, "default": 1920, "help": "16의 배수. 세로 쇼츠 1920, 가로 영상 1088"},
        "seed": {"type": "int", "title": "시작 번호", "default": 0, "help": "같은 번호면 같은 그림. 0이면 편마다 다르게"},
    }
    needs = ["scenes"]
    gives = ["file:pictures", "pictures.made"]

    def reads(self, step, params):
        return list(dict.fromkeys([*super().reads(step, params), *(name for key in ("style", "hero", "more") for name in keys_in(str(params.get(key) or "")))]))

    def check(self, step, later, flow_gives):
        wrong = [title for key, title in (("width", "너비"), ("height", "높이")) if (step["params"].get(key) or 0) % 16]
        return ([f"{', '.join(wrong)}는 16의 배수여야 함"] if wrong else []), []

    def run(self, job, ctx, params):
        try:
            return self._run(job, ctx, params)
        except (tools.PictureError, api.ComfyError) as exc:
            return Result("fail", str(exc))

    def _run(self, job, ctx, params):
        words = {key: fill(params[key], job.data).strip().rstrip(".,") for key in ("style", "hero", "more")}
        size, base = (params["width"], params["height"]), params["seed"] or job.id * 100 + 1
        kept_at = job.path("picture/drawn.json")
        kept = json.loads(kept_at.read_text("utf-8")) if kept_at.is_file() else {}
        source = {key: words[key] for key in ("hero", "style")}
        if (kept.get(CHANGED) or {}).get("from") == source:  # 앞에서 고친 주인공과 그림체. 앞 노드가 새로 골랐으면 새것으로
            words |= kept[CHANGED]["to"]
        want = ctx.memory.get("want")
        if want is None:
            want = self._wanted(job, ctx, kept, base, words)
            if any(words[key] != source[key] for key in source):
                kept[CHANGED] = {"from": source, "to": {key: words[key] for key in source}}
                self._save(kept_at, kept)
            ctx.memory["want"] = want

        hero, shown = job.path("picture/hero.png"), None
        if words["hero"] and any(tools.HERO in one["scene"] for one in want):
            about = {"text": f"{words['style']}. Full body front view of {words['hero']}, standing relaxed, friendly face, plain empty background. {self._end(words)}", "seed": base, "size": list(size)}
            if kept.get("hero") != about or not hero.is_file():
                if wait := api.rest(ctx):
                    return wait
                ctx.log.info("주인공 그리는 중")
                api.run(tools.graph(about["text"], base, *size), {tools.SAVED: hero})
                kept["hero"] = about
                self._save(kept_at, kept)
            shown = f"noda_hero_{job.id}.png"

        sent, count, made = False, 0, []
        for one in want:
            number, has = str(one["no"]), bool(shown) and tools.HERO in one["scene"]
            place = job.path("pictures") / f"{one['no']:02}.png"
            if has:
                first, _, rest = one["scene"].partition(tools.HERO)
                text = (f"{first}{tools.SAME}{rest.replace(tools.HERO, 'the same person')}. Keep the face, the hair and, unless the scene gives other clothes, the clothes of the reference image, but replace its plain background with the place of this scene. "
                        f"Keep its art style: {words['style']}. {self._end(words)}")
            else:
                text = f"{words['style']}. {one['scene'].replace(tools.HERO, 'a person')}. {words['style']}. {self._end(words)}"
            now = one | {"text": text, "size": list(size), "hero": kept["hero"] if has else None}
            if kept.get(number) != now or not place.is_file():
                if wait := api.rest(ctx):
                    return wait
                if has and not sent:
                    api.upload(hero, shown)
                    sent = True
                if place.is_file() and number in kept:  # 앞 그림은 지우지 않고 옮겨 둠
                    old = job.path("picture/before") / f"{one['no']:02}_{kept[number]['seed']}.png"
                    old.parent.mkdir(parents=True, exist_ok=True)
                    place.replace(old)
                spent = api.run(tools.graph(text, one["seed"], *size, shown if has else None), {tools.SAVED: place})
                kept[number] = now
                self._save(kept_at, kept)
                count += 1
                ctx.log.info("그림 %s/%s: %.0f초", one["no"], len(want), spent)
            made.append({"no": one["no"], "label": one["label"], "scene": one["scene"], "file": f"pictures/{place.name}", "seed": one["seed"]})
        for path in job.path("pictures").glob("*.png"):  # 장면이 줄었으면 남은 그림은 뺌
            if path.name not in {one["file"].rpartition("/")[2] for one in made}:
                job.path("picture/before").mkdir(parents=True, exist_ok=True)
                path.replace(job.path("picture/before") / path.name)
        return Result("ok", f"그림 {len(made)}장" + (f" 가운데 {count}장을 새로 그림" if 0 < count < len(made) else " 그대로" if not count else ""), data={"pictures.made": made})

    @staticmethod
    def _end(words):
        return f"The picture fills the whole frame edge to edge with no border. {words['more']}."

    @staticmethod
    def _save(path, kept):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")

    @staticmethod
    def _wanted(job, ctx, kept, base, words):
        """그릴 장면들. 앞에서 그린 뒤 받은 장면 글이 그대로면 그때 고친 글과 번호를 이어 씀. 주인공이나 그림체를 바꾸라고 했으면 words를 고침."""
        want = []
        for one in tools.scenes(job.data["scenes"]):
            had = kept.get(str(one["no"])) or {}
            same = had.get("source") == one["scene"]
            want.append(one | {"source": one["scene"], "scene": had["scene"] if same else one["scene"], "seed": had["seed"] if same else base})
        if not ctx.back_message or not kept:
            return want
        try:
            items = json.loads(ctx.back_message)
        except ValueError:
            items = None
        if isinstance(items, list) and items and all(isinstance(item, dict) and item.get("no") for item in items):  # 그림 검사가 고른 번호: 글은 두고 다시 그림
            fixed = {item["no"]: None for item in items}
        else:
            told = "\n".join(f"{one['no']}. {one['scene']}" + (f" [벌써 {again}번 다시 그렸지만 안 됨. 보여 줄 것: {one['label'] or '이 장면의 뜻'}]" if (again := one["seed"] - base) >= 2 else "") for one in want)
            known = {one["no"] for one in want}
            found = ctx.agent.run(f"## 주인공\n{words['hero'] or '(없음)'}\n\n## 그림체\n{words['style']}\n\n## 지금 장면들\n{told}", form=FIXED, name="fix",
                                  also=lambda said: [] if (said["scenes"] or said["hero"].strip() or said["style"].strip()) and all(one["no"] in known and one["scene"].strip() for one in said["scenes"])
                                  else ["바꿀 것이 하나는 있어야 하고, no는 지금 장면의 번호여야 함"])
            words |= {key: found[key].strip().rstrip(".,") for key in ("hero", "style") if found[key].strip()}
            fixed = {one["no"]: one["scene"].strip().rstrip(".") for one in found["scenes"]}
        for one in want:
            if one["no"] in fixed:
                one |= {"scene": fixed[one["no"]] or one["scene"], "seed": one["seed"] + 1}
        return want
