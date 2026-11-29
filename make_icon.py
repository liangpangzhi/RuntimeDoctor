# -*- coding: utf-8 -*-
"""生成"扳手 + 电脑"组合图标（与软件紫色主题一致），输出多尺寸 ICO 与 PNG。"""
import os
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.abspath(__file__))
S = 4                      # 超采样倍数（抗锯齿）
N = 512                    # 逻辑边长
W = N * S


def s(v):
    return int(round(v * S))


def rounded(draw, box, r, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def build_base():
    """紫色渐变圆角背景。"""
    grad = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    top = (0xB1, 0x8C, 0xFF)   # #b18cff
    bot = (0x6D, 0x28, 0xD9)   # #6d28d9
    for y in range(W):
        t = y / (W - 1)
        c = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        gd.line([(0, y), (W, y)], fill=c + (255,))
    mask = Image.new("L", (W, W), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, W - 1, W - 1], radius=s(108), fill=255)
    grad.putalpha(mask)
    return grad


def draw_computer(layer):
    """白色电脑显示器 + 底座，屏幕内有淡紫装饰。"""
    d = ImageDraw.Draw(layer)
    white = (255, 255, 255, 255)
    screen_bg = (238, 232, 252, 255)   # #eee8fc
    accent = (0x9B, 0x6C, 0xF5, 255)

    # 显示器外框
    rounded(d, [s(96), s(126), s(416), s(344)], s(26), fill=white)
    # 屏幕
    rounded(d, [s(120), s(150), s(392), s(312)], s(14), fill=screen_bg)
    # 屏幕内装饰：代表"运行库模块"的三条圆角条
    rounded(d, [s(146), s(178), s(300), s(192)], s(7), fill=accent)
    rounded(d, [s(146), s(204), s(348), s(218)], s(7), fill=(0xC4, 0xB0, 0xF5, 255))
    rounded(d, [s(146), s(230), s(268), s(244)], s(7), fill=(0xD8, 0xCB, 0xF8, 255))
    # 支架
    rounded(d, [s(240), s(344), s(272), s(386)], s(8), fill=white)
    # 底座
    rounded(d, [s(186), s(384), s(326), s(408)], s(12), fill=white)


def draw_wrench():
    """绘制一个开口扳手（头朝上），返回带透明通道的图层。"""
    pad = 40
    lay = Image.new("RGBA", (W + pad * 2, W + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    cx = W // 2 + pad
    silver = (248, 250, 252, 255)
    edge = (0x94, 0xA3, 0xB8, 255)
    hole = (0, 0, 0, 0)

    # 手柄
    rounded(d, [cx - s(19), s(196), cx + s(19), s(452)], s(18),
            fill=silver, outline=edge, width=max(1, s(2)))
    # 手柄尾部圆孔
    d.ellipse([cx - s(9), s(410), cx + s(9), s(428)], fill=hole)

    # 头部外圆
    hy = s(150)
    d.ellipse([cx - s(56), hy - s(56), cx + s(56), hy + s(56)],
              fill=silver, outline=edge, width=max(1, s(2)))
    # 内孔（挖空）
    d.ellipse([cx - s(30), hy - s(30), cx + s(30), hy + s(30)], fill=hole)
    # 开口楔形（从内孔向上切开到外缘）
    d.polygon([
        (cx - s(26), hy - s(6)),
        (cx + s(26), hy - s(6)),
        (cx + s(18), hy - s(64)),
        (cx - s(18), hy - s(64)),
    ], fill=hole)
    return lay


def compose():
    base = build_base()

    # 电脑
    comp = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw_computer(comp)
    base = Image.alpha_composite(base, comp)

    # 扳手：顺时针倾斜约 38°，置于右下前方
    wr = draw_wrench()
    wr = wr.rotate(-38, resample=Image.BICUBIC, expand=True)
    # 计算粘贴位置：让扳手中心落在显示器右下角
    ox = int(s(330) - wr.width / 2)
    oy = int(s(300) - wr.height / 2)
    tmp = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    tmp.paste(wr, (ox, oy))
    base = Image.alpha_composite(base, tmp)

    return base.resize((N, N), Image.LANCZOS)


def main():
    img = compose()
    png_path = os.path.join(ROOT, "app_icon.png")
    ico_path = os.path.join(ROOT, "app_icon.ico")
    img.save(png_path)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
             (128, 128), (256, 256)]
    img.save(ico_path, format="ICO", sizes=sizes)
    print("PNG ->", png_path, os.path.getsize(png_path), "bytes")
    print("ICO ->", ico_path, os.path.getsize(ico_path), "bytes")


if __name__ == "__main__":
    main()
