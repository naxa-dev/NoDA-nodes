"""글자와 칸을 그림으로: 자막 낱말, 첫 카드, 재생 막대, 마무리 글, 표지. 모양은 봇송 lib/hook2.py·request_intro.py·title_logo.py를 보고 다시 씀.

그림은 (색에 투명도를 곱한 것, 투명도) 짝으로 줌. 값은 float32 0~255와 0~1."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import size
from size import px

FONTS = Path(__file__).parent.parent / "fonts"
YELLOW, WHITE, INK, CREAM = (255, 216, 74), (255, 255, 255), (16, 16, 24), (255, 246, 214)


def font(points: float, title: bool = False):
    return ImageFont.truetype(str(FONTS / ("BlackHanSans-Regular.ttf" if title else "Pretendard-ExtraBold.otf")), px(points))


def ready(image: Image.Image):
    a = np.asarray(image.convert("RGBA"), np.float32)
    return a[..., :3] * (a[..., 3:] / 255), a[..., 3:] / 255


def wide(text: str, f, stroke: int = 0) -> int:
    return round(f.getlength(text)) + 2 * stroke


def fit(text: str, points: float, most: int, title: bool = False, stroke: float = 0):
    """most 픽셀 안에 들어가는 크기의 글꼴."""
    f = font(points, title)
    while wide(text, f, px(stroke) if stroke else 0) > most and points > 20:
        points *= .94
        f = font(points, title)
    return f


def outlined(text: str, f, fill, stroke: int, line=INK) -> Image.Image:
    up, down = f.getmetrics()
    image = Image.new("RGBA", (wide(text, f, stroke) + 4, up + down + 2 * stroke + 4), (0, 0, 0, 0))
    ImageDraw.Draw(image).text((stroke + 2, stroke + 2), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=line)
    return image


def wrap(text: str, f, most: int) -> list[str]:
    """낱말 사이에서 줄을 바꿈."""
    rows = [""]
    for word in text.split():
        longer = f"{rows[-1]} {word}".strip()
        if rows[-1] and f.getlength(longer) > most:
            rows.append(word)
        else:
            rows[-1] = longer
    return rows


def opening(tag: str, lines: list[str]) -> Image.Image:
    """첫 카드: 크림색 칸에 글, 왼쪽 위에 기울어진 꼬리표. 첫 줄이 가장 큼."""
    most, pad = min(px(940), size.W - px(120)), px(46)
    rows = []
    for number, line in enumerate(lines):
        f = font(70 if number == 0 else 50)
        rows += [(row, f, INK if number == 0 else (70, 70, 84)) for row in wrap(line, f, most - 2 * pad)]
    tall = sum(round(f.size * 1.34) for _, f, _ in rows) + 2 * pad + (px(20) if tag else 0)
    top = px(64) if tag else px(8)
    card = Image.new("RGBA", (most + px(16), tall + top + px(16)), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((px(8), top, px(8) + most, top + tall), px(34), fill=CREAM, outline=INK, width=px(6))
    y = top + pad + (px(20) if tag else 0)
    for row, f, colour in rows:
        d.text((px(8) + pad, y), row, font=f, fill=colour)
        y += round(f.size * 1.34)
    if tag:
        f = fit(tag, 60, most - px(120), title=True)
        stamp = Image.new("RGBA", (wide(tag, f) + px(64), round(f.size * 1.6)), (0, 0, 0, 0))
        s = ImageDraw.Draw(stamp)
        s.rounded_rectangle((0, 0, stamp.width - 1, stamp.height - 1), stamp.height // 2, fill=YELLOW, outline=INK, width=px(5))
        s.text((stamp.width // 2, stamp.height // 2), tag, font=f, fill=INK, anchor="mm")
        card.alpha_composite(stamp.rotate(4, expand=True, resample=Image.BICUBIC), (px(20), 0))
    return card


class Bar:
    """재생 막대: 표지, 제목, 작은 글, 소리를 따라 움직이는 막대, 얼마나 왔는지."""

    def __init__(self, title: str, sub: str, art: Image.Image):
        self.w, self.h = min(px(1000), size.W - px(80)), px(170)
        base = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rounded_rectangle((0, 0, self.w - 1, self.h - 1), px(36), fill=(12, 14, 24, 205))
        side = min(art.size)
        top = int((art.height - side) * .3)
        small = art.crop(((art.width - side) // 2, top, (art.width + side) // 2, top + side)).convert("RGBA").resize((px(130), px(130)), Image.LANCZOS)
        mask = Image.new("L", small.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), px(22), fill=255)
        small.putalpha(mask)
        base.alpha_composite(small, (px(20), px(20)))
        room = self.w - px(370)
        d.text((px(174), px(58)), title, font=fit(title, 56, room), fill=WHITE, anchor="lm")
        if sub:
            d.text((px(176), px(112)), sub, font=fit(sub, 33, room), fill=(190, 196, 210), anchor="lm")
        self.base = base

    def at(self, done: float, loud: float, t: float):
        image = self.base.copy()
        d = ImageDraw.Draw(image)
        for k in range(5):
            tall = px(14 + 54 * loud * (.5 + .5 * abs(np.sin(t * (5.1 + k * 1.7) + k))))
            x = self.w - px(152) + k * px(24)
            d.rounded_rectangle((x, px(118) - tall, x + px(14), px(118)), px(5), fill=YELLOW)
        left, right = px(176), self.w - px(30)
        d.rounded_rectangle((left, px(144), right, px(150)), px(3), fill=(90, 96, 110))
        d.rounded_rectangle((left, px(144), left + max(px(6), round((right - left) * min(1, max(0, done)))), px(150)), px(3), fill=YELLOW)
        return ready(image)


def words(line: str) -> list[dict]:
    """자막 한 줄: 낱말마다 흰 것과 노란 것, 놓을 자리(가운데에서 얼마나). 길면 두 줄."""
    most, gap, stroke = size.W - px(140), px(20), px(9)
    f = font(86)
    parts = line.split()
    wides = [wide(one, f) for one in parts]
    rows = [list(range(len(parts)))]
    if sum(wides) + gap * (len(parts) - 1) > most and len(parts) > 1:
        cut = min(range(1, len(parts)), key=lambda k: abs(sum(wides[:k]) - sum(wides[k:])))
        rows = [list(range(cut)), list(range(cut, len(parts)))]
    found = []
    for number, row in enumerate(rows):
        total = sum(wides[k] for k in row) + gap * (len(row) - 1)
        shrink = min(1.0, most / total)
        small, x = font(86 * shrink), -total * shrink / 2
        for k in row:
            w = wides[k] * shrink
            found.append({"plain": ready(outlined(parts[k], small, WHITE, stroke)), "lit": ready(outlined(parts[k], small, YELLOW, stroke)), "text": parts[k],
                          "x": x + w / 2, "y": (number - (len(rows) - 1) / 2) * px(112)})
            x += w + gap * shrink
    return found


def ending(lines: list[str]) -> Image.Image:
    """마무리 글. *별표로 감싼* 줄은 크고 노랗게."""
    rows = [(line.strip("* "), True) if line.startswith("*") else (line, False) for line in lines]
    pictures = [outlined(text, fit(text, 112 if big else 56, size.W - px(120), title=big, stroke=8), YELLOW if big else WHITE, px(8)) for text, big in rows]
    tall = sum(one.height for one in pictures) + px(10) * len(pictures)
    image, y = Image.new("RGBA", (size.W, max(1, tall)), (0, 0, 0, 0)), 0
    for one in pictures:
        image.alpha_composite(one, ((size.W - one.width) // 2, y))
        y += one.height + px(10)
    return image


def cover(picture: Image.Image, title: str, kicker: str) -> Image.Image:
    """표지: 그림 아래쪽을 어둡게 하고 제목. 제목 위에 작은 꼬리표."""
    image = fill(picture).convert("RGBA")
    shade = np.zeros((size.H, size.W, 4), np.uint8)
    shade[..., 3] = (np.clip((np.arange(size.H) / size.H - .5) / .32, 0, 1) ** 1.2 * 185)[:, None]
    image.alpha_composite(Image.fromarray(shade, "RGBA"))
    left, most, points = px(72), size.W - px(144), 150.0
    rows = wrap(title, font(points), most)
    while (len(rows) > 2 or max(font(points).getlength(row) for row in rows) > most) and points > 60:
        points *= .93
        rows = wrap(title, font(points), most)
    f = font(points)
    if len(rows) == 2:  # 두 줄이면 길이가 비슷하게: 한 낱말만 남지 않게
        parts = title.split()
        rows = min(([" ".join(parts[:k]), " ".join(parts[k:])] for k in range(1, len(parts))), key=lambda two: max(f.getlength(one) for one in two))
    step = round(f.size * 1.2)
    y = round(size.H * .79) - step * len(rows)
    glow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    for number, row in enumerate(rows):
        ImageDraw.Draw(glow).text((left, y + number * step), row, font=f, fill=(255, 170, 80, 190), stroke_width=px(12), stroke_fill=(255, 170, 80, 190))
    image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(px(14))))
    d = ImageDraw.Draw(image)
    for number, row in enumerate(rows):
        d.text((left, y + number * step), row, font=f, fill=(255, 248, 232), stroke_width=px(9), stroke_fill=(40, 24, 12))
    if kicker:
        small = fit(kicker, 46, most - px(60))
        tall = round(small.size * 1.7)
        d.rounded_rectangle((left, y - tall - px(14), left + wide(kicker, small) + px(52), y - px(14)), px(14), fill=(176, 106, 44, 235))
        d.text((left + px(26), y - px(14) - tall // 2), kicker, font=small, fill=WHITE, anchor="lm")
    return image.convert("RGB")


def fill(picture: Image.Image) -> Image.Image:
    """화면을 꽉 채우게 자름. 위아래를 자를 때는 얼굴이 있는 위쪽을 더 남김."""
    k = max(size.W / picture.width, size.H / picture.height)
    big = picture.convert("RGB").resize((max(size.W, round(picture.width * k)), max(size.H, round(picture.height * k))), Image.LANCZOS)
    x, y = (big.width - size.W) // 2, round((big.height - size.H) * .35)
    return big.crop((x, y, x + size.W, y + size.H))


def put(frame: np.ndarray, picture, cx: float, cy: float, alpha: float = 1.0, scale: float = 1.0) -> None:
    """frame 위에 가운데를 (cx, cy)에 맞춰 얹음."""
    if alpha <= .003:
        return
    colour, a = picture
    if abs(scale - 1) > .004:
        h, w = a.shape[:2]
        shape = max(1, round(w * scale)), max(1, round(h * scale))
        colour, a = cv2.resize(colour, shape, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR), cv2.resize(a, shape, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)[..., None]
    h, w = a.shape[:2]
    x, y = round(cx - w / 2), round(cy - h / 2)
    x0, y0, x1, y1 = max(0, x), max(0, y), min(size.W, x + w), min(size.H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    part, cut = frame[y0:y1, x0:x1], (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x))
    part *= 1 - a[cut] * alpha
    part += colour[cut] * alpha
