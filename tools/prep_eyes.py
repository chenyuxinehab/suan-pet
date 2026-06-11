"""从半身像中提取眼珠贴图，生成桌宠用的眼睛参数。

原理：把照片里每只眼睛的"虹膜圆"抠出来，居中贴在一个深棕色大圆盘上，
得到一张可以在眼眶蒙版下自由移动的"眼球"贴图。中立位置时眼球贴图
与照片原眼完全重合，所以静止时看起来就是原照片。
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

# 全分辨率坐标（suan_loaf.png, 1250x2395，全身趴姿）
IMAGE = "suan_loaf.png"
EYES = {
    "left": {"cx": 357, "cy": 1217, "rx": 72, "ry": 57},
    "right": {"cx": 645, "cy": 1247, "rx": 75, "ry": 55},
}
DARK = (38, 24, 14)  # 眼球底盘深棕色


def make_eyeball(img: Image.Image, e: dict, name: str) -> int:
    """返回眼球贴图半径。"""
    cx, cy = e["cx"], e["cy"]
    # 虹膜取样半径要足够大：最大偏转时照片虹膜仍能盖满整个眼眶，
    # 避免露出底盘形成不自然的边
    iris_r = round(max(e["rx"], e["ry"]) * 1.35)
    ball_r = round(max(e["rx"], e["ry"]) * 2.2)
    box = (cx - iris_r, cy - iris_r, cx + iris_r, cy + iris_r)
    iris = img.crop(box).convert("RGBA")
    mask = Image.new("L", iris.size, 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([6, 6, iris_r * 2 - 6, iris_r * 2 - 6], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(iris_r * 0.10))

    ball = Image.new("RGBA", (ball_r * 2, ball_r * 2), DARK + (255,))
    ball.paste(iris, (ball_r - iris_r, ball_r - iris_r), mask)

    # 圆盘整体羽化外缘
    edge = Image.new("L", ball.size, 0)
    d = ImageDraw.Draw(edge)
    d.ellipse([2, 2, ball_r * 2 - 2, ball_r * 2 - 2], fill=255)
    edge = edge.filter(ImageFilter.GaussianBlur(4))
    ball.putalpha(edge)
    ball.save(ASSETS / f"eyeball_{name}.png")
    return ball_r


def make_lid(img: Image.Image, e: dict, name: str) -> None:
    """眼皮贴图：取眼睛上方的毛发，垂直翻转拉伸，加椭圆羽化蒙版。"""
    cx, cy, rx, ry = e["cx"], e["cy"], e["rx"], e["ry"]
    w, h = round(2.7 * rx), round(2.5 * ry)
    src = img.crop((cx - w // 2, cy - ry - round(1.3 * ry),
                    cx + w // 2, cy - ry)).convert("RGB")
    src = src.transpose(Image.Transpose.FLIP_TOP_BOTTOM).resize((w, h))
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([w * 0.04, h * 0.04, w * 0.96, h * 0.96], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(w * 0.05))
    lid = src.convert("RGBA")
    lid.putalpha(mask)
    lid.save(ASSETS / f"lid_{name}.png")


def sample_lid_color(arr: np.ndarray, cx: int, cy: int, ry: int) -> list:
    # 取眼睛正上方一条毛发的平均色作眼皮颜色
    strip = arr[cy - ry - 70 : cy - ry - 15, cx - 60 : cx + 60, :3]
    return [int(v) for v in strip.reshape(-1, 3).mean(axis=0)]


def make_tail_segments() -> dict:
    """尾巴骨骼链：竖直素材按长度切 7 节，相邻节用交叉淡化重叠带衔接。

    tail_big.png 是横向的（尾尖朝左），先转成竖直（尾尖朝上）。
    每节绕自己的关节旋转，重叠带在小角度差下无缝。
    """
    from scipy import ndimage

    n, ov = 7, 28
    img = Image.open(ASSETS / "tail_big.png").transpose(Image.Transpose.ROTATE_270)
    arr = np.array(img)
    h, w = arr.shape[:2]
    hb = h / n

    # 愈合毛发里的"针孔"（早期绿色清除留下的散点低 alpha 残伤）：
    # 闭运算填补 alpha 凹坑，孔位 RGB 用邻域值补上并压绿
    A = arr[..., 3]
    filled = ndimage.grey_closing(A, size=(7, 7))
    holes = (filled.astype(np.int32) - A.astype(np.int32)) > 25
    for c in range(3):
        arr[..., c] = np.where(
            holes, ndimage.grey_closing(arr[..., c], size=(7, 7)),
            arr[..., c])
    arr[..., 3] = np.where(holes, filled, A)
    g = arr[..., 1].astype(np.int32)
    arr[..., 1] = np.minimum(g, arr[..., 0].astype(np.int32) + 2).astype(np.uint8)
    # 尾根下段把烙进素材的渐隐乘法补回（乘法不会把透明区变出内容）
    yy = np.arange(h, dtype=np.float32)[:, None]
    d = (h - yy) / h          # 0=尾根（底） 1=尾尖（顶）
    boost = 1 + 3.5 * np.clip(1 - d / 0.28, 0, 1)
    arr[..., 3] = np.minimum(arr[..., 3] * boost, 255).astype(np.uint8)

    # 尾根收窄成圆润的茎：底段宽度向轴心做超椭圆衰减，去掉矩形直角
    xs = np.arange(w, dtype=np.float32)[None, :]
    bottom60 = arr[-60:, :, 3].astype(np.float32)
    axis0 = float((bottom60.sum(0) * np.arange(w)).sum()
                  / max(bottom60.sum(), 1))
    # 下半段轮廓低通平滑：宽度自然延续，但把直角、尖角磨成圆弧
    A = arr[..., 3].astype(np.float32)
    solid = ((A > 60) * 255).astype(np.uint8)
    big = np.array(Image.fromarray(solid).filter(ImageFilter.GaussianBlur(14)),
                   dtype=np.float32)
    rounded = ((big > 150) * 255).astype(np.uint8)
    rounded = np.array(Image.fromarray(rounded).filter(ImageFilter.GaussianBlur(5)),
                       dtype=np.float32)
    zw = np.clip((0.58 - d) / 0.15, 0, 1)   # 只作用于下半段，平滑过渡
    A_new = A * (1 - zw) + np.minimum(A, rounded) * zw
    arr[..., 3] = A_new.astype(np.uint8)

    # 右缘 d 0.27-0.62 段有一个凸出的角（带灰色绒边），
    # 沿平滑基准线削齐：基准从 (d=0.30, x=260) 缓降到 (d=0.60, x=257)
    b_line = 260 - 3 * np.clip((d - 0.30) / 0.30, 0, 1)
    in_band = ((d > 0.27) & (d < 0.62)).astype(np.float32)
    cut = 1 / (1 + np.exp((xs - b_line) / 2.5))
    factor = 1 - in_band * (1 - cut)
    arr[..., 3] = (arr[..., 3] * factor).astype(np.uint8)

    # 温和的 alpha 对比度：压掉松散的半透明绒毛
    an = arr[..., 3].astype(np.float32) / 255
    arr[..., 3] = (np.power(an, 1.25) * 255).astype(np.uint8)

    # 轻柔化：只磨掉硬切边，不扩大半透明区
    a_img = Image.fromarray(arr[..., 3])
    soft = np.array(a_img.filter(ImageFilter.GaussianBlur(1.2)),
                    dtype=np.float32)
    arr[..., 3] = np.minimum(arr[..., 3].astype(np.float32),
                             soft * 1.04).astype(np.uint8)

    # 颜色匹配：尾巴照片光线偏暗，按身体毛色均值做每通道增益校正；
    # 底段本来就亮，增益向 1 递减；高光用软膝滚降避免削顶
    body = np.array(Image.open(ASSETS / IMAGE))
    bm = body[..., 3] > 200
    sel = body[300:1000, 300:1000]
    selm = bm[300:1000, 300:1000]
    body_mean = sel[selm, :3].mean(axis=0)
    tm = arr[..., 3] > 150
    tail_mean = arr[tm][:, :3].mean(axis=0)
    gain = np.clip(body_mean / np.maximum(tail_mean, 1), 0.8, 1.6)
    row_fade = 1 - 0.30 * np.clip(1 - d / 0.40, 0, 1)
    row_gain = 1 + (gain[None, None, :] - 1) * row_fade[..., None]
    lin = arr[..., :3].astype(np.float32) * row_gain
    knee = 215.0
    soft = knee + (255 - knee) * (1 - np.exp(-(lin - knee) / (255 - knee)))
    arr[..., :3] = np.where(lin < knee, lin, soft).astype(np.uint8)
    print("tail color gain:", [round(float(g), 3) for g in gain])
    # 尾巴轴心：底部 60 行的 alpha 加权重心
    bottom = arr[-60:, :, 3].astype(np.float32)
    xs = np.arange(w)
    axis_x = float((bottom.sum(0) * xs).sum() / max(bottom.sum(), 1))

    # 完整竖直素材交给运行时做连续切片弯曲，无需预分节
    Image.fromarray(arr).save(ASSETS / "tail_vert.png")
    return {
        "vert": "tail_vert.png", "asset_h": h, "asset_w": w,
        "axis_x": axis_x,
        "pivot": [600, 480], "len": 1400,
    }


def main() -> None:
    img = Image.open(ASSETS / IMAGE)
    arr = np.array(img)
    params = {"image": IMAGE, "size": list(img.size), "eyes": {}}
    params["tail"] = make_tail_segments()
    for name, e in EYES.items():
        ball_r = make_eyeball(img, e, name)
        make_lid(img, e, name)
        params["eyes"][name] = {
            **e,
            "ball": f"eyeball_{name}.png",
            "ball_r": ball_r,
            "lid": f"lid_{name}.png",
            "lid_color": sample_lid_color(arr, e["cx"], e["cy"], e["ry"]),
        }
    (ASSETS / "rig.json").write_text(json.dumps(params, indent=2))
    print("done", params["eyes"]["left"]["lid_color"], params["eyes"]["right"]["lid_color"])


if __name__ == "__main__":
    main()
