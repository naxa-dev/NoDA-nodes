"""ComfyUI 끄기: NoDA가 켠 것만. 다른 일을 하고 있으면 그대로 둠."""
from noda_packs.comfy import api, app

from common import run_code
from common.node import Node, Result


class Off(Node):
    title = "ComfyUI 끄기"
    about = "'ComfyUI 켜기'가 켠 ComfyUI를 끕니다. 사람이 켜 둔 것과 다른 일을 하고 있는 것은 끄지 않고 그냥 지나갑니다. ComfyUI를 쓰는 마지막 노드 뒤에 둡니다."
    retries = 0

    def run(self, job, ctx, params):
        if not run_code.launched(app.NAME):
            return Result("ok", "NoDA가 켠 것이 아니라 그대로 둠")
        try:
            if api.busy():
                return Result("ok", "다른 일을 하고 있어 그대로 둠")
        except (api.ComfyError, ValueError):
            pass  # 대답이 없으면 끔
        run_code.close(app.NAME)
        return Result("ok", "ComfyUI를 끔")
