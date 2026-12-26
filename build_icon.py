"""生成软件专属多尺寸高清 Windows 图标 (app_icon.ico)"""

from PIL import Image, ImageDraw, ImageFont
import os


def create_app_icon(out_path: str) -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 圆角深邃工业蓝黑底板
    draw.rounded_rectangle((12, 12, 244, 244), radius=52, fill=(15, 23, 42, 255), outline=(59, 130, 246, 255), width=8)

    # 橙金渐变感内徽章环（象征激光能量焦点与贝塞尔矢量路径）
    draw.arc((36, 36, 220, 220), start=200, end=340, fill=(245, 158, 11, 255), width=10)
    draw.arc((36, 36, 220, 220), start=20, end=160, fill=(16, 185, 129, 255), width=10)

    # 四个贝塞尔锚点方块
    for cx, cy, col in [
        (46, 96, (245, 158, 11, 255)),
        (210, 96, (245, 158, 11, 255)),
        (46, 160, (16, 185, 129, 255)),
        (210, 160, (16, 185, 129, 255)),
    ]:
        draw.rectangle((cx - 9, cy - 9, cx + 9, cy + 9), fill=col, outline=(255, 255, 255, 255), width=2)

    # 中心醒目 "AI" 字样
    font = None
    for fpath in ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/segoeui.ttf"]:
        if os.path.exists(fpath):
            try:
                font = ImageFont.truetype(fpath, 102)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), "AI", font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) // 2 - bbox[0]
    ty = (size - th) // 2 - bbox[1] - 8
    draw.text((tx, ty), "AI", fill=(255, 255, 255, 255), font=font)

    # 底部小标签 "EZCAD"
    sub_font = None
    for fpath in ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/msyhbd.ttc"]:
        if os.path.exists(fpath):
            try:
                sub_font = ImageFont.truetype(fpath, 26)
                break
            except Exception:
                pass
    if sub_font:
        sb = draw.textbbox((0, 0), "EZCAD2", font=sub_font)
        sw = sb[2] - sb[0]
        draw.text(((size - sw) // 2 - sb[0], 186 - sb[1]), "EZCAD2", fill=(52, 211, 153, 255), font=sub_font)

    img.save(
        out_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )


if __name__ == "__main__":
    target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")
    create_app_icon(target)
    print("Generated icon:", target)
