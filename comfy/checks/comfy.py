"""이 PC의 ComfyUI가 켜져 있는지."""
import json
from urllib.request import urlopen

from common import packs

TITLE = "ComfyUI"
ABOUT = "이 PC의 그래픽카드로 노래와 그림을 만듭니다. 부를 때마다 내는 돈은 없습니다."


def steps():
    return ["ComfyUI를 켭니다(run_nvidia_gpu.bat). 검은 창은 그대로 둡니다.",
            f"브라우저에서 {packs.settings_of('comfy')['url']} 이 열리는지 봅니다.",
            "주소가 다르면 data/config_override.json에 packs.comfy.url로 적습니다."]


def check():
    url = packs.settings_of("comfy")["url"].rstrip("/")
    try:
        with urlopen(url + "/queue", timeout=5) as answer:
            json.load(answer)
    except (OSError, ValueError):
        return f"ComfyUI가 꺼져 있음({url}). ComfyUI를 켠 뒤 이어 해 주세요"
    return None
