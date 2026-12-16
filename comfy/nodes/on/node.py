"""ComfyUI 켜기: 켜져 있는지 보고, 꺼져 있으면 켜서 준비될 때까지 기다림."""
from noda_packs.comfy import api, app

from common.node import Node, Result


class On(Node):
    title = "ComfyUI 켜기"
    about = ("ComfyUI가 켜져 있는지 보고, 꺼져 있으면 켜서 준비될 때까지 기다립니다. 이미 켜져 있으면 그냥 지나갑니다. 노래나 그림을 만드는 노드 앞에 둡니다. "
             "사람에게 묻고 오래 기다릴 수 있는 곳 뒤에도 하나 더 두면, 그 사이 꺼졌어도 다시 켭니다. 쓸 모델 파일이 있는지도 봅니다.")
    uses = ["comfy_app"]
    readies = ["comfy"]
    params = {
        "wait": {"type": "bool", "title": "켜질 때까지 기다리기", "default": True, "help": "끄면 켜기만 하고 바로 다음 노드로 감. flow 맨 앞에 두면 켜지는 동안 다른 일을 함. 쓰기 바로 앞에는 켠 것을 하나 더 두세요"},
        "models": {"type": "list", "title": "있어야 할 모델 파일", "default": [], "help": "파일 이름. 하나라도 없으면 여기서 멈추고 알려 줌. 비우면 보지 않음"},
        "wait_s": {"type": "int", "title": "몇 초까지 기다리기", "min": 10, "default": 300, "help": "켜지는 데 보통 1분 안쪽"},
    }

    def run(self, job, ctx, params):
        try:
            had = app.ready()
            if not had and not params["wait"]:
                app.launch()
                return Result("ok", "켜는 중. 기다리지 않고 다음으로")
            if not had:
                ctx.log.info("ComfyUI가 꺼져 있어 켭니다")
                app.start(params["wait_s"], say=ctx.log.info)
            if params["models"] and (lost := [one for one in params["models"] if one not in api.models()]):
                return Result("fail", f"ComfyUI에 모델 파일이 없음: {', '.join(lost)}. ComfyUI의 models 폴더에 넣은 뒤 다시 해 주세요.")
        except api.ComfyError as exc:
            return Result("fail", str(exc))
        return Result("ok", "이미 켜져 있음" if had else "ComfyUI를 켬")
