"""그림 넘기기와 흔들림. 봇송 엔진 lib/stillfx.py(2026-12-08)에서 옮김: 크기를 size에서 읽고, 카드 모양 배치와 자막은 뺌.

장면 둘(A, B)과 얼마나 넘어갔는지(p, 0~1)를 받아 한 장을 줌. 값은 float32 0~255, RGB."""
import math

import cv2
import numpy as np

import size


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_back(x, k=1.3):
    x = clamp(x) - 1
    return 1 + (k + 1) * x ** 3 + k * x ** 2


def zoom(a, z, cx=0.5, cy=0.5, rot=0.0):
    h, w = a.shape[:2]
    m = cv2.getRotationMatrix2D((cx * w, cy * h), rot, z)
    m[0, 2] += w / 2 - cx * w
    m[1, 2] += h / 2 - cy * h
    return cv2.warpAffine(a, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def shift(a, dx, dy):
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(a, m, (a.shape[1], a.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def soft_blur(a, sigma):
    if sigma < 0.5:
        return a
    small = cv2.resize(a, (size.W // 4, size.H // 4), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), max(0.5, sigma / 4))
    return cv2.resize(small, (size.W, size.H), interpolation=cv2.INTER_LINEAR)


_grid = {}


def grid(w, h):
    if (w, h) not in _grid:
        _grid[(w, h)] = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return _grid[(w, h)]



def t_dissolve(A, B, p, tr, fx):
    e = ease(p)
    return A * (1 - e) + B * e


def t_whip(A, B, p, tr, fx):
    e = ease(p)
    d = tr.get("dir", "left")
    if d in ("left", "right"):
        off = size.W * e * (-1 if d == "left" else 1)
        f = shift(A, off, 0)
        bb = shift(B, off + (size.W if d == "left" else -size.W), 0)
        m = np.zeros((size.H, size.W, 1), np.float32)
        lo = int(round(size.W + off)) if d == "left" else 0
        hi = size.W if d == "left" else int(round(off))
        m[:, max(0, min(size.W, lo)):max(0, min(size.W, hi))] = 1
        k = (int(1 + 230 * math.sin(math.pi * p)), 1)
    else:
        off = size.H * e * (-1 if d == "up" else 1)
        f = shift(A, 0, off)
        bb = shift(B, 0, off + (size.H if d == "up" else -size.H))
        m = np.zeros((size.H, size.W, 1), np.float32)
        lo = int(round(size.H + off)) if d == "up" else 0
        hi = size.H if d == "up" else int(round(off))
        m[max(0, min(size.H, lo)):max(0, min(size.H, hi))] = 1
        k = (1, int(1 + 300 * math.sin(math.pi * p)))
    f = f * (1 - m) + bb * m
    return cv2.blur(f, k) if max(k) > 2 else f


def zoom_blur(a, strength, n=7):
    if strength < 0.004:
        return a
    acc = np.zeros_like(a)
    for i in range(n):
        acc += zoom(a, 1 + strength * i / (n - 1))
    return acc / n


def t_zoom_blur(A, B, p, tr, fx):
    e = ease(p)
    return zoom_blur(A * (1 - e) + B * e, 0.13 * math.sin(math.pi * p))


def t_wipe_line(A, B, p, tr, fx):
    e = ease(p)
    d = tr.get("dir", "right")
    out = A.copy()
    col = np.array(fx.accent, np.float32)
    if d == "down":
        ly = int(size.H * e)
        out[:ly] = B[:ly]
        g = np.exp(-((np.arange(size.H, dtype=np.float32) - ly) ** 2) / (2 * 9 ** 2))[:, None, None]
        out = out + g * col * 1.6 * (0 < e < 1)
    else:
        lx = int(size.W * e) if d == "right" else int(size.W * (1 - e))
        if d == "right":
            out[:, :lx] = B[:, :lx]
        else:
            out[:, lx:] = B[:, lx:]
        g = np.exp(-((np.arange(size.W, dtype=np.float32) - lx) ** 2) / (2 * 9 ** 2))[None, :, None]
        y0, y1 = 0, size.H
        out[y0:y1] = out[y0:y1] + g * col * 1.6 * (0 < e < 1)
    return np.minimum(out, 255)


def t_flash(A, B, p, tr, fx):
    base = t_dissolve(A, B, clamp((p - 0.38) / 0.24), tr, fx)
    w = (1 - abs(2 * p - 1)) ** 1.6
    return base * (1 - 0.82 * w) + 255 * 0.82 * w


def t_light_leak(A, B, p, tr, fx):
    base = t_dissolve(A, B, p, tr, fx)
    gx, gy = grid(size.W // 8, size.H // 8)
    xn, yn = gx / (size.W // 8), gy / (size.H // 8)
    pos = -0.6 + 2.4 * p
    band = np.exp(-((xn + 0.55 * yn) - pos) ** 2 / 0.09) * math.sin(math.pi * p)
    band = cv2.resize(band, (size.W, size.H), interpolation=cv2.INTER_LINEAR)[..., None]
    warm = np.array([255, 150, 70], np.float32) * band * 0.55 + np.array([255, 225, 170], np.float32) * band ** 3 * 0.35
    return np.minimum(base + warm, 255)


def t_iris(A, B, p, tr, fx):
    e = ease(p)
    gx, gy = grid(size.W, size.H)
    cx, cy = size.W / 2, 860
    dist = np.sqrt((gx - cx) ** 2 + (gy - cy) ** 2)
    r = e * math.hypot(size.W, size.H) * 0.62
    m = np.clip((r - dist) / 28, 0, 1)[..., None]
    out = A * (1 - m) + B * m
    ring = np.exp(-((dist - r) ** 2) / (2 * 3.0 ** 2))[..., None] * (1 - p) * 0.8
    return np.minimum(out + ring * 255, 255)


def t_slices(A, B, p, tr, fx):
    n = tr.get("n", 4)
    st = 0.12
    out = A.copy()
    for k in range(n):
        x0, x1 = k * size.W // n, (k + 1) * size.W // n
        e = ease_out((p - k * st) / (1 - (n - 1) * st))
        off = int(round((1 - e) * size.H)) * (1 if k % 2 == 0 else -1)
        if e <= 0:
            continue
        if off >= 0:
            out[off:, x0:x1] = B[:size.H - off, x0:x1]
        else:
            out[:size.H + off, x0:x1] = B[-off:, x0:x1]
    return out


def t_blinds(A, B, p, tr, fx):
    n = tr.get("n", 8)
    hs = size.H / n
    out = A.copy()
    for k in range(n):
        e = ease((p - k * 0.05) / (1 - (n - 1) * 0.05))
        c = (k + 0.5) * hs
        a, b = int(round(c - e * hs / 2)), int(round(c + e * hs / 2 + 0.5))
        if b > a:
            out[a:b] = B[a:b]
    return out


def _flip(img, ang, side, fill):
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    w2, d = size.W / 2 * c, 0.22 * s * size.H
    src = np.float32([[0, 0], [size.W, 0], [size.W, size.H], [0, size.H]])
    if side > 0:
        dst = np.float32([[size.W / 2 - w2, -d / 2], [size.W / 2 + w2, d / 2], [size.W / 2 + w2, size.H - d / 2], [size.W / 2 - w2, size.H + d / 2]])
    else:
        dst = np.float32([[size.W / 2 - w2, d / 2], [size.W / 2 + w2, -d / 2], [size.W / 2 + w2, size.H + d / 2], [size.W / 2 - w2, size.H - d / 2]])
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(img, m, (size.W, size.H), flags=cv2.INTER_LINEAR, borderValue=0)
    mask = cv2.warpPerspective(np.ones((size.H, size.W), np.float32), m, (size.W, size.H), flags=cv2.INTER_LINEAR, borderValue=0)[..., None]
    return warped * mask + fill * (1 - mask)


def t_card_flip(A, B, p, tr, fx):
    fill = cv2.resize(cv2.resize((A + B) * 0.5, (size.W // 16, size.H // 16), interpolation=cv2.INTER_AREA), (size.W, size.H)) * 0.3
    e = ease(p)
    if e < 0.5:
        return _flip(A, e * 2 * 89, 1, fill)
    return _flip(B, (1 - e) * 2 * 89, -1, fill)


def t_slide_push(A, B, p, tr, fx):
    e = ease_back(p, 0.9)
    d = tr.get("dir", "left")
    if d == "left":
        return np.where(_side_mask(size.W - size.W * e, 1), shift(B, size.W - size.W * e, 0), shift(A, -size.W * e, 0))
    if d == "right":
        return np.where(_side_mask(size.W * e, -1), shift(B, size.W * e - size.W, 0), shift(A, size.W * e, 0))
    off = size.H - size.H * e
    m = np.zeros((size.H, size.W, 1), bool)
    m[max(0, int(off)):] = True
    return np.where(m, shift(B, 0, off), shift(A, 0, -size.H * e))


def _side_mask(x, sign):
    m = np.zeros((size.H, size.W, 1), bool)
    x = int(round(x))
    if sign > 0:
        m[:, max(0, min(size.W, x)):] = True
    else:
        m[:, :max(0, min(size.W, x))] = True
    return m


def t_blur_through(A, B, p, tr, fx):
    s = 26 * math.sin(math.pi * p)
    e = ease(p)
    return soft_blur(A, s) * (1 - e) + soft_blur(B, s) * e


def t_spin_zoom(A, B, p, tr, fx):
    if p < 0.5:
        q = ease(p * 2)
        f = zoom(A, 1 + 0.45 * q, rot=28 * q)
    else:
        q = ease((1 - p) * 2)
        f = zoom(B, 1 + 0.45 * q, rot=-28 * q)
    return zoom_blur(f, 0.1 * math.sin(math.pi * p), 5)


def t_glitch(A, B, p, tr, fx):
    f = (A if p < 0.5 else B).copy()
    s = math.sin(math.pi * p)
    rng = np.random.default_rng(int(p * 1000) + fx.seed)
    dx = int(20 * s)
    if dx:
        f[..., 0] = np.roll(f[..., 0], dx, axis=1)
        f[..., 2] = np.roll(f[..., 2], -dx, axis=1)
    for _ in range(7):
        y = int(rng.integers(0, size.H - 80))
        h = int(rng.integers(12, 80))
        f[y:y + h] = np.roll(f[y:y + h], int(rng.integers(-70, 70) * s), axis=1)
    f[::4] *= 1 - 0.18 * s
    return f


TRANS = {"dissolve": t_dissolve, "whip": t_whip, "zoom_blur": t_zoom_blur, "wipe_line": t_wipe_line,
         "flash": t_flash, "light_leak": t_light_leak, "iris": t_iris, "slices": t_slices, "blinds": t_blinds,
         "card_flip": t_card_flip, "slide_push": t_slide_push, "blur_through": t_blur_through,
         "spin_zoom": t_spin_zoom, "glitch": t_glitch}
