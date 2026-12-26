"""
内置激光打标测试样图生成器
用于无图快速验证：中英文混合字体尖角还原、多层嵌套镂空字（回/国/品/®/B/8/A/O）、模糊抗锯齿边缘调和曲线增强效果。
"""

from __future__ import annotations

import io
import os
from PIL import Image, ImageDraw, ImageFont, ImageFilter


def _load_cjk_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = "C:/Windows/Fonts"
    candidates = (
        ["msyhbd.ttc", "simhei.ttf", "dengb.ttf", "msyh.ttc", "simsun.ttc"]
        if bold
        else ["simsun.ttc", "msyh.ttc", "kaiti.ttf", "simhei.ttf"]
    )
    for fname in candidates:
        fpath = os.path.join(win_fonts, fname)
        if os.path.exists(fpath):
            try:
                return ImageFont.truetype(fpath, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_sample_image(kind: str = "font_plate") -> bytes:
    """生成真实带抗锯齿灰阶过渡的 PNG/JPG 样图字节流。"""
    if kind == "seal_stamp":
        img = Image.new("RGB", (640, 640), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        # 外圆环印章边框 + 五角星 + 环绕文字（考验圆弧三次贝塞尔拟合与尖角同时存在）
        draw.ellipse((55, 55, 585, 585), outline=(25, 25, 25), width=22)
        draw.ellipse((88, 88, 552, 552), outline=(25, 25, 25), width=6)

        import math
        cx, cy, r_outer, r_inner = 320, 275, 82, 33
        star_pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            r = r_outer if i % 2 == 0 else r_inner
            star_pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        draw.polygon(star_pts, fill=(20, 20, 20))

        f_big = _load_cjk_font(62, bold=True)
        f_sub = _load_cjk_font(40, bold=True)
        draw.text((138, 392), "精密激光智造", fill=(20, 20, 20), font=f_big)
        draw.text((185, 472), "NO.8806A", fill=(35, 35, 35), font=f_sub)
        # 模拟轻微扫描柔化（验证调和曲线拉陡边缘的能力）
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))

    elif kind == "blurry_jpg":
        # 模拟客户发来的微信压缩低清模糊 JPG 铭牌图
        img = Image.new("RGB", (520, 300), (246, 246, 246))
        draw = ImageDraw.Draw(img)
        draw.rectangle((18, 18, 502, 282), outline=(35, 35, 35), width=7)
        f1 = _load_cjk_font(54, bold=True)
        f2 = _load_cjk_font(34, bold=False)
        draw.text((46, 46), "铭牌刻印测试回品", fill=(30, 30, 30), font=f1)
        draw.text((48, 132), "MODEL: EZ-2026B / 50W", fill=(45, 45, 45), font=f2)
        draw.text((48, 195), "SN: A809-B608-Q0", fill=(45, 45, 45), font=f2)
        img = img.filter(ImageFilter.GaussianBlur(radius=1.25))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=62)
        return buf.getvalue()

    else:
        # 默认：高要求中英文双字体 + 多重嵌套镂空字标牌 ("回国品®" + "LASER 8AB0")
        img = Image.new("RGB", (820, 460), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((24, 24, 796, 436), radius=28, outline=(18, 18, 18), width=12)

        f_title = _load_cjk_font(82, bold=True)
        f_serif = _load_cjk_font(58, bold=False)
        f_en = _load_cjk_font(56, bold=True)

        draw.text((66, 62), "激光雕刻回国品", fill=(15, 15, 15), font=f_title)
        draw.text((68, 188), "宋体衬线尖角测试®", fill=(22, 22, 22), font=f_serif)
        draw.text((68, 286), "EZCAD2 AI8.0 #B8A0", fill=(15, 15, 15), font=f_en)

        # 右侧装饰几何徽标（圆环嵌套菱形，同时检验圆弧+直角+多重镂空）
        draw.ellipse((635, 185, 765, 315), fill=(18, 18, 18))
        draw.ellipse((660, 210, 740, 290), fill=(255, 255, 255))
        draw.polygon([(700, 224), (726, 250), (700, 276), (674, 250)], fill=(18, 18, 18))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
