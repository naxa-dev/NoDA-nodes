"""화면의 크기. 프로그램이 시작할 때 한 번 정하고, 모두 여기서 읽음."""
W, H, FPS, U = 1080, 1920, 30, 1.0  # U: 글자와 칸의 배율(짧은 쪽이 1080일 때 1)


def use(width: int, height: int, fps: int) -> None:
    global W, H, FPS, U
    W, H, FPS, U = width, height, fps, min(width, height) / 1080


def px(value: float) -> int:
    return max(1, round(value * U))
