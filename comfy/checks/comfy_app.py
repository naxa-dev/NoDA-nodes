"""ComfyUI가 켜져 있거나, NoDA가 켤 수 있는지(설치된 자리를 아는지)."""
TITLE = "ComfyUI 켜기"
ABOUT = "ComfyUI가 꺼져 있을 때 NoDA가 켤 수 있게, 설치된 자리를 한 번 적어 둡니다."


def steps():
    return ["ComfyUI가 설치된 폴더를 엽니다.",
            "그 안의 python.exe를 찾습니다(보통 python_embeded 폴더).",
            "data/config_override.json에 packs.comfy.comfy_python으로 그 경로를 적습니다."]


def check():
    import sys

    from common import packs
    if packs.SHARED not in sys.modules:
        packs.mount()
    from noda_packs.comfy import app
    return None if app.ready() else app.find()[1]
