"""
CorelDRAW X4 SP2 风格图像灰度化与调和曲线（Tone Curve）预处理引擎
流程：导入图片 (透明通道白底合成) -> 灰度转换 -> 超分与边缘锐化 -> 单调三次样条调和曲线 (PCHIP)
"""

from __future__ import annotations

import io
from typing import List, Tuple, Dict, Any
import numpy as np
import cv2
from PIL import Image


def load_image_to_grayscale(
    image_bytes: bytes,
    bg_white: bool = True,
    invert: bool = False,
) -> Tuple[np.ndarray, Tuple[int, int]]:
    """
    读取任意 JPG/PNG/BMP/WebP 图像并安全转换为 8-bit 灰度矩阵。
    针对透明底 PNG Logo/文字，自动合成到纯白底（或黑底），避免透明像素 RGB=(0,0,0) 导致全黑。
    返回: (gray_uint8 [H, W], (orig_w, orig_h))
    """
    pil_img = Image.open(io.BytesIO(image_bytes))
    orig_w, orig_h = pil_img.size

    if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
        rgba = pil_img.convert("RGBA")
        bg_color = (255, 255, 255, 255) if bg_white else (0, 0, 0, 255)
        background = Image.new("RGBA", rgba.size, bg_color)
        composited = Image.alpha_composite(background, rgba).convert("RGB")
    else:
        composited = pil_img.convert("RGB")

    rgb = np.array(composited, dtype=np.float32)
    # ITU-R BT.601 标准亮度灰度转换（与 CorelDRAW 灰度模式一致）
    gray = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    gray_u8 = np.clip(np.round(gray), 0, 255).astype(np.uint8)

    if invert:
        gray_u8 = 255 - gray_u8

    return gray_u8, (orig_w, orig_h)


def compute_histogram(gray_u8: np.ndarray) -> List[int]:
    """计算 0~255 灰度直方图，供前端调和曲线背景展示。"""
    hist = cv2.calcHist([gray_u8], [0], None, [256], [0, 256]).flatten()
    return [int(v) for v in hist]


def build_tone_curve_lut(control_points: List[Tuple[float, float]]) -> np.ndarray:
    """
    构建 CorelDRAW X4 风格调和曲线（Tone Curve）256 级浮点查找表。
    采用 Fritsch-Carlson 单调三次 Hermite 样条插值 (PCHIP)，保证曲线平滑且不产生过冲振荡。
    control_points: [(x0, y0), (x1, y1), ...], 坐标范围 [0, 255]
    返回: shape=(256,), dtype=float32, 值域 [0.0, 255.0]
    """
    if not control_points:
        return np.arange(256, dtype=np.float32)

    # 排序并去重相同 X 坐标
    pts = sorted([(float(np.clip(x, 0, 255)), float(np.clip(y, 0, 255))) for x, y in control_points], key=lambda p: p[0])
    dedup_x: List[float] = []
    dedup_y: List[float] = []
    for x, y in pts:
        if dedup_x and abs(x - dedup_x[-1]) < 1e-3:
            dedup_y[-1] = y
        else:
            dedup_x.append(x)
            dedup_y.append(y)

    xs = np.array(dedup_x, dtype=np.float64)
    ys = np.array(dedup_y, dtype=np.float64)
    grid = np.arange(256, dtype=np.float64)

    if len(xs) == 1:
        return np.full(256, ys[0], dtype=np.float32)

    lut = np.empty(256, dtype=np.float64)
    # 左右端点外采用水平截断（同 CorelDRAW / Photoshop 曲线黑场白场截断行为）
    left_mask = grid <= xs[0]
    right_mask = grid >= xs[-1]
    lut[left_mask] = ys[0]
    lut[right_mask] = ys[-1]

    mid_mask = (~left_mask) & (~right_mask)
    if not np.any(mid_mask):
        return np.clip(lut, 0.0, 255.0).astype(np.float32)

    if len(xs) == 2:
        lut[mid_mask] = np.interp(grid[mid_mask], xs, ys)
        return np.clip(lut, 0.0, 255.0).astype(np.float32)

    # PCHIP 单调三次样条斜率估计
    h = np.diff(xs)
    delta = np.diff(ys) / h
    n = len(xs)
    m = np.zeros(n, dtype=np.float64)

    m[0] = delta[0]
    m[-1] = delta[-1]
    for k in range(1, n - 1):
        if delta[k - 1] * delta[k] <= 0.0:
            m[k] = 0.0
        else:
            w1 = 2.0 * h[k] + h[k - 1]
            w2 = h[k] + 2.0 * h[k - 1]
            m[k] = (w1 + w2) / (w1 / delta[k - 1] + w2 / delta[k])

    # 分段三次 Hermite 求值
    xq = grid[mid_mask]
    idx = np.searchsorted(xs, xq, side="right") - 1
    idx = np.clip(idx, 0, n - 2)

    hk = h[idx]
    t = (xq - xs[idx]) / hk
    t2 = t * t
    t3 = t2 * t

    h00 = 2.0 * t3 - 3.0 * t2 + 1.0
    h10 = t3 - 2.0 * t2 + t
    h01 = -2.0 * t3 + 3.0 * t2
    h11 = t3 - t2

    lut[mid_mask] = h00 * ys[idx] + h10 * hk * m[idx] + h01 * ys[idx + 1] + h11 * hk * m[idx + 1]
    return np.clip(lut, 0.0, 255.0).astype(np.float32)


def preprocess_for_tracing(
    image_bytes: bytes,
    control_points: List[Tuple[float, float]],
    invert: bool = False,
    bg_white: bool = True,
    upscale: int = 2,
    denoise_strength: float = 0.35,
    sharpen_amount: float = 0.6,
) -> Dict[str, Any]:
    """
    执行完整预处理流水线：
    1. 透明通道处理 + 灰度转换
    2. 双边保边去噪 (抑制 JPG 8x8 块伪影，同时保持文字笔画边缘锐利)
    3. Lanczos4 超分辨率重采样 (恢复抗锯齿文字的亚像素笔画几何)
    4. USM 锐化增强 (消除模糊字体笔画粘连)
    5. 应用连续浮点调和曲线 (Tone Curve)
    """
    gray_u8, (orig_w, orig_h) = load_image_to_grayscale(
        image_bytes=image_bytes,
        bg_white=bg_white,
        invert=invert,
    )

    histogram = compute_histogram(gray_u8)

    # 限制极端大图的超分倍率，确保响应迅速且内存可控
    max_dim = max(orig_w, orig_h)
    effective_upscale = int(np.clip(upscale, 1, 3))
    if max_dim * effective_upscale > 4200:
        effective_upscale = max(1, 4200 // max_dim)

    work = gray_u8

    # 1. 双边保边去噪（消除 JPG 压缩噪点但保留文字陡峭边缘）
    if denoise_strength > 0.01:
        sigma_color = 12.0 + 38.0 * float(denoise_strength)
        sigma_space = 2.0 + 3.0 * float(denoise_strength)
        work = cv2.bilateralFilter(work, d=5, sigmaColor=sigma_color, sigmaSpace=sigma_space)

    # 2. Lanczos4 亚像素超分放大（对小字号字体边缘还原极为关键）
    if effective_upscale > 1:
        work = cv2.resize(
            work,
            (orig_w * effective_upscale, orig_h * effective_upscale),
            interpolation=cv2.INTER_LANCZOS4,
        )

    work_f = work.astype(np.float32)

    # 3. USM 文字边缘锐化
    if sharpen_amount > 0.01:
        sigma = 1.0 * effective_upscale
        blurred = cv2.GaussianBlur(work_f, (0, 0), sigmaX=sigma, sigmaY=sigma)
        work_f = np.clip(work_f + float(sharpen_amount) * 1.25 * (work_f - blurred), 0.0, 255.0)

    # 4. 应用连续浮点调和曲线 LUT（线性插值查询，避免 8-bit 量化台阶）
    lut = build_tone_curve_lut(control_points)
    idx_low = np.floor(work_f).astype(np.int32)
    idx_high = np.minimum(idx_low + 1, 255)
    frac = work_f - idx_low
    curved_float = lut[idx_low] * (1.0 - frac) + lut[idx_high] * frac
    curved_float = np.clip(curved_float, 0.0, 255.0)

    # 同时生成原图尺寸下的调和曲线+锐化去噪真实预览图（供前端精确对照）
    if effective_upscale > 1:
        preview_f = cv2.resize(curved_float, (orig_w, orig_h), interpolation=cv2.INTER_AREA)
    else:
        preview_f = curved_float
    preview_u8 = np.clip(np.round(preview_f), 0, 255).astype(np.uint8)

    return {
        "orig_gray_u8": gray_u8,
        "preview_gray_u8": preview_u8,
        "curved_float": curved_float,
        "orig_width": orig_w,
        "orig_height": orig_h,
        "effective_upscale": effective_upscale,
        "histogram": histogram,
        "lut": [round(float(v), 2) for v in lut],
    }


def encode_gray_to_png_bytes(gray_u8: np.ndarray) -> bytes:
    """将 8-bit 灰度图编码为 PNG 字节流。"""
    ok, buf = cv2.imencode(".png", gray_u8)
    if not ok:
        raise RuntimeError("PNG 编码失败")
    return buf.tobytes()
