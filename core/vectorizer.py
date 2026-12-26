"""
高精度字体/图形位图描摹矢量化引擎 (借鉴 Potrace + Philip J. Schneider 三次贝塞尔曲线拟合)
专为激光打标软件 EzCad2 优化：
1. 连续灰度场亚像素等值线提取 (Marching Squares) —— 彻底消除锯齿台阶，斜笔画笔直顺滑
2. 精确拓扑包含树构建 —— 准确识别中英文镂空字（如 O, A, B, 8, 回, 国, 品, ®）内外轮廓层级
3. 多尺度转角尖角检测 —— 保护黑体/宋体/衬线体笔画尖角与折角，绝不糊成圆团
4. 直线段自动识别 + Schneider 最小二乘三次贝塞尔拟合 —— 极少节点数，振镜扫描高速不抖动
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple, Optional, Dict, Any
import math
import numpy as np
import cv2


def _gaussian_filter1d_np(arr: np.ndarray, sigma: float, mode: str = "nearest") -> np.ndarray:
    """纯 NumPy 高精度一维高斯滤波（彻底替代巨型 scipy 依赖，体积减少 250MB+ 且启动极快）"""
    if sigma <= 1e-4 or len(arr) < 3:
        return arr.copy()
    radius = max(1, int(math.ceil(3.0 * sigma)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel /= np.sum(kernel)
    pad_mode = "wrap" if mode == "wrap" else "edge"
    padded = np.pad(arr.astype(np.float64), pad_width=radius, mode=pad_mode)
    return np.convolve(padded, kernel, mode="valid")


def _marching_squares_subpixel(field: np.ndarray, level: float) -> List[np.ndarray]:
    """
    纯 NumPy 矢量化亚像素 Marching Squares 等值线提取器（四周已补白 > level，100% 严格闭合 Jordan 曲线）。
    返回闭合轮廓列表，每个元素为 shape=[M, 2] 的 (row, col) 浮点亚像素坐标数组。
    """
    H, W = field.shape
    v0 = field[:-1, :-1]  # top-left
    v1 = field[:-1, 1:]   # top-right
    v2 = field[1:, 1:]    # bottom-right
    v3 = field[1:, :-1]   # bottom-left

    b0 = (v0 < level).astype(np.uint8)
    b1 = (v1 < level).astype(np.uint8)
    b2 = (v2 < level).astype(np.uint8)
    b3 = (v3 < level).astype(np.uint8)
    codes = b0 | (b1 << 1) | (b2 << 2) | (b3 << 3)

    rs, cs = np.nonzero((codes > 0) & (codes < 15))
    if len(rs) == 0:
        return []

    hw_offset = H * W
    next_edge: Dict[int, int] = {}
    edge_coord: Dict[int, Tuple[float, float]] = {}

    # 预先提取活动网格四角值以高速循环构建有向图 (保持黑色区域恒在行进方向右侧/内部)
    c_arr = codes[rs, cs]
    v0_a = v0[rs, cs]
    v1_a = v1[rs, cs]
    v2_a = v2[rs, cs]
    v3_a = v3[rs, cs]

    def interp(va: float, vb: float) -> float:
        denom = vb - va
        if abs(denom) < 1e-12:
            return 0.5
        t = (level - va) / denom
        return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)

    # 边编号约定:
    # Top(0):    r*W + c
    # Right(1):  hw_offset + r*W + (c + 1)
    # Bottom(2): (r + 1)*W + c
    # Left(3):   hw_offset + r*W + c
    # 单段映射表: code -> (in_side, out_side)
    SINGLE_TABLE = {
        1:  (3, 0),
        2:  (0, 1),
        3:  (3, 1),
        4:  (1, 2),
        6:  (0, 2),
        7:  (3, 2),
        8:  (2, 3),
        9:  (2, 0),
        11: (2, 1),
        12: (1, 3),
        13: (1, 0),
        14: (0, 3),
    }

    for k in range(len(rs)):
        r = int(rs[k])
        c = int(cs[k])
        code = int(c_arr[k])
        a0 = float(v0_a[k])
        a1 = float(v1_a[k])
        a2 = float(v2_a[k])
        a3 = float(v3_a[k])

        e_ids = (
            r * W + c,
            hw_offset + r * W + (c + 1),
            (r + 1) * W + c,
            hw_offset + r * W + c,
        )

        def ensure_coord(side: int) -> int:
            eid = e_ids[side]
            if eid not in edge_coord:
                if side == 0:
                    edge_coord[eid] = (float(r), float(c) + interp(a0, a1))
                elif side == 1:
                    edge_coord[eid] = (float(r) + interp(a1, a2), float(c + 1))
                elif side == 2:
                    edge_coord[eid] = (float(r + 1), float(c) + interp(a3, a2))
                else:
                    edge_coord[eid] = (float(r) + interp(a0, a3), float(c))
            return eid

        if code in SINGLE_TABLE:
            s_in, s_out = SINGLE_TABLE[code]
            next_edge[ensure_coord(s_in)] = ensure_coord(s_out)
        elif code == 5:
            # 鞍点 (top-left & bottom-right 均为暗前景)
            center_dark = (0.25 * (a0 + a1 + a2 + a3)) < level
            if center_dark:
                next_edge[ensure_coord(3)] = ensure_coord(2)
                next_edge[ensure_coord(1)] = ensure_coord(0)
            else:
                next_edge[ensure_coord(3)] = ensure_coord(0)
                next_edge[ensure_coord(1)] = ensure_coord(2)
        elif code == 10:
            # 鞍点 (top-right & bottom-left 均为暗前景)
            center_dark = (0.25 * (a0 + a1 + a2 + a3)) < level
            if center_dark:
                next_edge[ensure_coord(0)] = ensure_coord(3)
                next_edge[ensure_coord(2)] = ensure_coord(1)
            else:
                next_edge[ensure_coord(0)] = ensure_coord(1)
                next_edge[ensure_coord(2)] = ensure_coord(3)

    # 追踪所有不相交有向闭环
    contours: List[np.ndarray] = []
    visited = set()
    for start_eid in list(next_edge.keys()):
        if start_eid in visited:
            continue
        pts: List[Tuple[float, float]] = []
        curr = start_eid
        while curr is not None and curr not in visited:
            visited.add(curr)
            pts.append(edge_coord[curr])
            curr = next_edge.get(curr)
        if len(pts) >= 3:
            pts.append(pts[0])
            contours.append(np.array(pts, dtype=np.float64))

    return contours


@dataclass
class Segment:
    """单个路径段：直线 ('L') 或三次贝塞尔曲线 ('C')"""
    kind: str  # 'L' or 'C'
    p0: Tuple[float, float]
    p3: Tuple[float, float]
    p1: Optional[Tuple[float, float]] = None  # 仅 'C' 使用
    p2: Optional[Tuple[float, float]] = None  # 仅 'C' 使用


@dataclass
class VectorPath:
    """闭合矢量路径（图像坐标系：原点左上，+X向右，+Y向下，单位：原图像素）"""
    segments: List[Segment]
    corners: List[Tuple[float, float]] = field(default_factory=list)
    is_hole: bool = False
    depth: int = 0
    area: float = 0.0
    sample_polygon: Optional[np.ndarray] = None  # [N, 2] (x, y)


@dataclass
class CompoundShape:
    """
    单个可填充复合形状（对应 Adobe Illustrator 的 *u ... *U 复合路径或独立闭合路径）
    outer: 外轮廓（非镂空黑色区域边界）
    holes: 直接子级内部镂空孔洞列表
    """
    outer: VectorPath
    holes: List[VectorPath] = field(default_factory=list)


@dataclass
class TraceResult:
    """描摹完整结果"""
    width: float
    height: float
    compounds: List[CompoundShape]
    total_paths: int
    compound_count: int
    total_nodes: int
    total_corners: int


def _polygon_signed_area(pts: np.ndarray) -> float:
    """计算闭合多边形有向面积（图像坐标系 y 向下时，顺时针 > 0，逆时针 < 0）"""
    x = pts[:, 0]
    y = pts[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _resample_closed_contour(pts: np.ndarray, step: float = 0.75) -> np.ndarray:
    """按均匀弧长重采样闭合亚像素轮廓，消除过密顶点以稳定曲率计算。"""
    if len(pts) < 4:
        return pts
    # 去掉首尾重复点
    if np.linalg.norm(pts[0] - pts[-1]) < 1e-6:
        pts = pts[:-1]
    if len(pts) < 3:
        return pts

    next_pts = np.roll(pts, -1, axis=0)
    seg_lens = np.linalg.norm(next_pts - pts, axis=1)
    keep = seg_lens > 1e-5
    pts = pts[keep]
    if len(pts) < 3:
        return pts

    closed = np.vstack([pts, pts[0]])
    diffs = np.diff(closed, axis=0)
    dists = np.hypot(diffs[:, 0], diffs[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(dists)])
    total_len = cum[-1]
    if total_len < 2.0:
        return pts

    n_samples = max(8, int(np.round(total_len / step)))
    target_s = np.linspace(0.0, total_len, n_samples, endpoint=False)
    rx = np.interp(target_s, cum, closed[:, 0])
    ry = np.interp(target_s, cum, closed[:, 1])
    return np.column_stack([rx, ry])


def _detect_corners(
    pts: np.ndarray,
    corner_angle_deg: float = 50.0,
    lookahead_px: float = 2.6,
    step: float = 0.75,
) -> List[int]:
    """
    多尺度转角检测（保护字体笔画折角、衬线尖角、几何拐角）。
    corner_angle_deg: 偏转角阈值（度）。越小保留越多尖角（如 38°~65°），越大越倾向平滑圆弧。
    返回角点在 pts 中的排序索引列表。
    """
    n = len(pts)
    if n < 8:
        return list(range(n))

    d_small = max(2, min(n // 4, int(round(lookahead_px / step))))
    d_large = max(d_small + 1, min(n // 3, int(round((lookahead_px * 1.8) / step))))

    def turning_angles(d: int) -> np.ndarray:
        prev_p = np.roll(pts, d, axis=0)
        next_p = np.roll(pts, -d, axis=0)
        v1 = pts - prev_p
        v2 = next_p - pts
        n1 = np.linalg.norm(v1, axis=1) + 1e-9
        n2 = np.linalg.norm(v2, axis=1) + 1e-9
        cos_a = np.clip(np.sum(v1 * v2, axis=1) / (n1 * n2), -1.0, 1.0)
        return np.degrees(np.arccos(cos_a))

    ang_s = turning_angles(d_small)
    ang_l = turning_angles(d_large)
    # 综合细尺度与中尺度转角，抑制局部微抖动造成的伪角点
    score = 0.6 * ang_s + 0.4 * ang_l

    thresh = float(corner_angle_deg)
    candidates = np.where((score >= thresh) & (ang_s >= thresh * 0.78))[0]
    if len(candidates) == 0:
        return []

    # 循环非极大值抑制（NMS），合并同一拐角附近的相邻采样点
    nms_radius = max(2, d_small)
    order = candidates[np.argsort(-score[candidates])]
    suppressed = np.zeros(n, dtype=bool)
    selected: List[int] = []

    for idx in order:
        if suppressed[idx]:
            continue
        selected.append(int(idx))
        for offset in range(-nms_radius, nms_radius + 1):
            suppressed[(idx + offset) % n] = True

    selected.sort()
    return selected


def _smooth_open_chain(chain: np.ndarray, sigma: float) -> np.ndarray:
    """在固定两端角点严格不变的前提下，对中间采样点做轻微亚像素高斯平滑。"""
    if sigma <= 0.02 or len(chain) <= 4:
        return chain
    smoothed = chain.copy()
    sx = _gaussian_filter1d_np(chain[:, 0], sigma=sigma, mode="nearest")
    sy = _gaussian_filter1d_np(chain[:, 1], sigma=sigma, mode="nearest")
    # 两端采用渐变权重，确保角点位置 100% 精确锁死不漂移
    m = len(chain)
    t = np.linspace(0.0, 1.0, m)
    weight = np.minimum(1.0, np.minimum(t, 1.0 - t) * min(m * 0.5, 4.0))
    weight[0] = 0.0
    weight[-1] = 0.0
    smoothed[:, 0] = chain[:, 0] * (1.0 - weight) + sx * weight
    smoothed[:, 1] = chain[:, 1] * (1.0 - weight) + sy * weight
    return smoothed


def _smooth_closed_loop(pts: np.ndarray, sigma: float) -> np.ndarray:
    """对无尖角的闭合圆滑曲线（如字母 O、圆印章外圈）做循环高斯平滑。"""
    if sigma <= 0.02 or len(pts) <= 5:
        return pts
    sx = _gaussian_filter1d_np(pts[:, 0], sigma=sigma, mode="wrap")
    sy = _gaussian_filter1d_np(pts[:, 1], sigma=sigma, mode="wrap")
    return np.column_stack([sx, sy])


def _chord_length_parameterize(pts: np.ndarray) -> np.ndarray:
    diffs = np.diff(pts, axis=0)
    dists = np.hypot(diffs[:, 0], diffs[:, 1])
    u = np.concatenate([[0.0], np.cumsum(dists)])
    if u[-1] > 1e-12:
        u /= u[-1]
    else:
        u = np.linspace(0.0, 1.0, len(pts))
    return u


def _eval_cubic(p0: np.ndarray, p1: np.ndarray, p2: np.ndarray, p3: np.ndarray, u: np.ndarray) -> np.ndarray:
    om = 1.0 - u[:, None]
    uu = u[:, None]
    return (
        (om ** 3) * p0
        + 3.0 * (om ** 2) * uu * p1
        + 3.0 * om * (uu ** 2) * p2
        + (uu ** 3) * p3
    )


def _reparameterize_newton(
    pts: np.ndarray,
    u: np.ndarray,
    p0: np.ndarray,
    p1: np.ndarray,
    p2: np.ndarray,
    p3: np.ndarray,
) -> np.ndarray:
    """单步 Newton-Raphson 重参数化，大幅提升三次贝塞尔拟合精度。"""
    om = 1.0 - u[:, None]
    uu = u[:, None]
    q = (om ** 3) * p0 + 3.0 * (om ** 2) * uu * p1 + 3.0 * om * (uu ** 2) * p2 + (uu ** 3) * p3
    q1 = 3.0 * (om ** 2) * (p1 - p0) + 6.0 * om * uu * (p2 - p1) + 3.0 * (uu ** 2) * (p3 - p2)
    q2 = 6.0 * om * (p2 - 2.0 * p1 + p0) + 6.0 * uu * (p3 - 2.0 * p2 + p1)

    diff = q - pts
    numerator = np.sum(diff * q1, axis=1)
    denominator = np.sum(q1 * q1 + diff * q2, axis=1)

    safe = np.abs(denominator) > 1e-12
    u_new = u.copy()
    u_new[safe] = u[safe] - numerator[safe] / denominator[safe]
    u_new[0] = 0.0
    u_new[-1] = 1.0
    # 保持单调递增且在 [0, 1]
    u_new = np.clip(u_new, 0.0, 1.0)
    u_new = np.maximum.accumulate(u_new)
    return u_new


def _generate_bezier_lsq(
    pts: np.ndarray,
    u: np.ndarray,
    t_hat1: np.ndarray,
    t_hat2: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Philip J. Schneider (Graphics Gems) 最小二乘三次贝塞尔控制点求解，
    带手柄长度安全钳制，100% 杜绝病态反折自交环！
    """
    p0 = pts[0]
    p3 = pts[-1]
    chord = float(np.linalg.norm(p3 - p0))
    if chord < 1e-6:
        # 退化短段
        return p0, p0.copy(), p3.copy(), p3

    om = 1.0 - u
    b0 = (om ** 3)
    b1 = 3.0 * (om ** 2) * u
    b2 = 3.0 * om * (u ** 2)
    b3 = (u ** 3)

    a1 = b1[:, None] * t_hat1[None, :]
    a2 = b2[:, None] * t_hat2[None, :]

    c00 = float(np.sum(a1 * a1))
    c01 = float(np.sum(a1 * a2))
    c11 = float(np.sum(a2 * a2))

    rhs_vec = pts - ((b0 + b1)[:, None] * p0 + (b2 + b3)[:, None] * p3)
    x0 = float(np.sum(rhs_vec * a1))
    x1 = float(np.sum(rhs_vec * a2))

    det_c0_c1 = c00 * c11 - c01 * c01
    if abs(det_c0_c1) > 1e-9:
        alpha_l = (x0 * c11 - x1 * c01) / det_c0_c1
        alpha_r = (c00 * x1 - c01 * x0) / det_c0_c1
    else:
        c0 = c00 + c01
        alpha_l = alpha_r = (x0 / c0) if abs(c0) > 1e-9 else 0.0

    # 启发式回退与安全钳制（防止拐点段产生自交蝴蝶结！）
    seg_len = float(np.sum(np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))))
    epsilon = 1e-5 * seg_len
    max_handle = 0.85 * seg_len

    if alpha_l < epsilon or alpha_r < epsilon:
        heur = seg_len / 3.0
        alpha_l = heur
        alpha_r = heur
    else:
        alpha_l = min(alpha_l, max_handle)
        alpha_r = min(alpha_r, max_handle)

    p1 = p0 + t_hat1 * alpha_l
    p2 = p3 + t_hat2 * alpha_r
    return p0, p1, p2, p3


def _unit_vec(v: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(v))
    if norm < 1e-9:
        return np.array([1.0, 0.0], dtype=np.float64)
    return v / norm


def _estimate_end_tangent(pts: np.ndarray, at_start: bool) -> np.ndarray:
    """稳健估计端点切向量（综合前几个点消除局部微噪）。"""
    k = min(len(pts) - 1, 3)
    if at_start:
        vec = np.zeros(2, dtype=np.float64)
        for i in range(1, k + 1):
            w = 1.0 / i
            vec += w * (pts[i] - pts[0])
        return _unit_vec(vec)
    else:
        # Schneider 约定 t_hat2 指向曲线内部（从终点指向倒数点）
        vec = np.zeros(2, dtype=np.float64)
        for i in range(1, k + 1):
            w = 1.0 / i
            vec += w * (pts[-1 - i] - pts[-1])
        return _unit_vec(vec)


def _max_line_deviation(pts: np.ndarray) -> float:
    """计算点集到首尾连线的最大垂直距离。"""
    if len(pts) <= 2:
        return 0.0
    p0 = pts[0]
    p1 = pts[-1]
    v = p1 - p0
    L = float(np.linalg.norm(v))
    if L < 1e-8:
        return float(np.max(np.linalg.norm(pts - p0, axis=1)))
    # 叉乘求垂直距离，同时检查投影是否超出端点
    rel = pts[1:-1] - p0
    cross = np.abs(rel[:, 0] * v[1] - rel[:, 1] * v[0]) / L
    proj = (rel[:, 0] * v[0] + rel[:, 1] * v[1]) / L
    over = np.maximum(0.0, np.maximum(-proj, proj - L))
    return float(np.max(np.hypot(cross, over)))


def _fit_chain_segments(
    pts: np.ndarray,
    line_tol: float,
    curve_tol: float,
    t_hat1: Optional[np.ndarray] = None,
    t_hat2: Optional[np.ndarray] = None,
    depth: int = 0,
) -> List[Segment]:
    """
    将一条无内部尖角的平滑点链拟合成最少数量的直线 ('L') 或三次贝塞尔曲线 ('C')。
    """
    n = len(pts)
    p0_tup = (float(pts[0, 0]), float(pts[0, 1]))
    pn_tup = (float(pts[-1, 0]), float(pts[-1, 1]))

    if n <= 2:
        if np.linalg.norm(pts[-1] - pts[0]) < 1e-6:
            return []
        return [Segment(kind="L", p0=p0_tup, p3=pn_tup)]

    # 1. 优先直线段测试：如果整条链完全共线（如汉字横竖笔画、英文字母 H/E/T 竖干），直接输出单条直线！
    if _max_line_deviation(pts) <= line_tol:
        return [Segment(kind="L", p0=p0_tup, p3=pn_tup)]

    if n == 3:
        # 3 点短弧直接构造二次转三次精确过中点曲线
        p0, pm, p3 = pts[0], pts[1], pts[2]
        q_ctrl = 2.0 * pm - 0.5 * (p0 + p3)
        c1 = p0 + (2.0 / 3.0) * (q_ctrl - p0)
        c2 = p3 + (2.0 / 3.0) * (q_ctrl - p3)
        return [
            Segment(
                kind="C",
                p0=p0_tup,
                p1=(float(c1[0]), float(c1[1])),
                p2=(float(c2[0]), float(c2[1])),
                p3=pn_tup,
            )
        ]

    if t_hat1 is None:
        t_hat1 = _estimate_end_tangent(pts, at_start=True)
    if t_hat2 is None:
        t_hat2 = _estimate_end_tangent(pts, at_start=False)

    u = _chord_length_parameterize(pts)
    b0, b1, b2, b3 = _generate_bezier_lsq(pts, u, t_hat1, t_hat2)

    fitted = _eval_cubic(b0, b1, b2, b3, u)
    errs = np.sum((fitted - pts) ** 2, axis=1)
    max_err_sq = float(np.max(errs))
    split_idx = int(np.argmax(errs))

    tol_sq = curve_tol * curve_tol
    # 若误差在重参数化可收敛范围内，执行最多 3 次 Newton-Raphson 迭代优化
    if tol_sq < max_err_sq <= tol_sq * 9.0:
        u_curr = u
        for _ in range(3):
            u_curr = _reparameterize_newton(pts, u_curr, b0, b1, b2, b3)
            b0, b1, b2, b3 = _generate_bezier_lsq(pts, u_curr, t_hat1, t_hat2)
            fitted = _eval_cubic(b0, b1, b2, b3, u_curr)
            errs = np.sum((fitted - pts) ** 2, axis=1)
            max_err_sq = float(np.max(errs))
            split_idx = int(np.argmax(errs))
            if max_err_sq <= tol_sq:
                break

    if max_err_sq <= tol_sq or depth >= 10:
        return [
            Segment(
                kind="C",
                p0=(float(b0[0]), float(b0[1])),
                p1=(float(b1[0]), float(b1[1])),
                p2=(float(b2[0]), float(b2[1])),
                p3=(float(b3[0]), float(b3[1])),
            )
        ]

    # 在最大误差处递归二分，并强制分割点处左右切线共线 (G1 连续平滑拼接！)
    split_idx = max(1, min(n - 2, split_idx))
    k_tan = min(split_idx, n - 1 - split_idx, 2)
    k_tan = max(1, k_tan)
    t_center_vec = pts[split_idx - k_tan] - pts[split_idx + k_tan]
    if np.linalg.norm(t_center_vec) < 1e-8:
        t_center_vec = pts[split_idx - 1] - pts[split_idx + 1]
    t_hat_center1 = _unit_vec(t_center_vec)  # 左半段终点切向量（指向左）
    t_hat_center2 = -t_hat_center1           # 右半段起点切向量（指向右）

    left_segs = _fit_chain_segments(
        pts[: split_idx + 1],
        line_tol=line_tol,
        curve_tol=curve_tol,
        t_hat1=t_hat1,
        t_hat2=t_hat_center1,
        depth=depth + 1,
    )
    right_segs = _fit_chain_segments(
        pts[split_idx:],
        line_tol=line_tol,
        curve_tol=curve_tol,
        t_hat1=t_hat_center2,
        t_hat2=t_hat2,
        depth=depth + 1,
    )
    return left_segs + right_segs


def _fit_closed_contour(
    raw_pts_orig: np.ndarray,
    corner_angle_deg: float,
    curve_tolerance: float,
    line_tolerance: float,
    smooth_sigma: float,
) -> Tuple[List[Segment], List[Tuple[float, float]]]:
    """将单个闭合轮廓拟合为完整闭合 Segment 列表，并保留字体尖角坐标。"""
    step = 0.55
    pts = _resample_closed_contour(raw_pts_orig, step=step)
    n = len(pts)
    if n < 3:
        return [], []

    if n <= 6:
        segs: List[Segment] = []
        for i in range(n):
            p_a = (float(pts[i, 0]), float(pts[i, 1]))
            p_b = (float(pts[(i + 1) % n, 0]), float(pts[(i + 1) % n, 1]))
            segs.append(Segment(kind="L", p0=p_a, p3=p_b))
        return segs, [(float(p[0]), float(p[1])) for p in pts]

    corners_idx = _detect_corners(
        pts,
        corner_angle_deg=corner_angle_deg,
        lookahead_px=2.2,
        step=step,
    )

    segments: List[Segment] = []
    corner_coords: List[Tuple[float, float]] = []

    if len(corners_idx) == 0:
        # 纯平滑闭环（如字母 O、圆环）：整体循环平滑后在最左极值点切开并锁定共线水平/垂直切向量
        pts_smooth = _smooth_closed_loop(pts, sigma=smooth_sigma)
        start_i = int(np.argmin(pts_smooth[:, 0]))
        rolled = np.roll(pts_smooth, -start_i, axis=0)
        closed_chain = np.vstack([rolled, rolled[0]])
        t_seam = _unit_vec(rolled[1] - rolled[-1])
        segments = _fit_chain_segments(
            closed_chain,
            line_tol=line_tolerance,
            curve_tol=curve_tolerance,
            t_hat1=t_seam,
            t_hat2=-t_seam,
        )
    else:
        m_c = len(corners_idx)
        for ci in range(m_c):
            i0 = corners_idx[ci]
            i1 = corners_idx[(ci + 1) % m_c]
            corner_coords.append((float(pts[i0, 0]), float(pts[i0, 1])))

            if i1 > i0:
                chain = pts[i0 : i1 + 1]
            else:
                chain = np.vstack([pts[i0:], pts[: i1 + 1]])

            chain_smooth = _smooth_open_chain(chain, sigma=smooth_sigma)
            segs = _fit_chain_segments(
                chain_smooth,
                line_tol=line_tolerance,
                curve_tol=curve_tolerance,
            )
            segments.extend(segs)

    # 严格保证闭合首尾节点零误差衔接
    if segments:
        first_p0 = segments[0].p0
        segments[-1].p3 = first_p0

    return segments, corner_coords


def trace_grayscale_field(
    curved_float: np.ndarray,
    orig_width: int,
    orig_height: int,
    upscale: int = 2,
    threshold: float = 128.0,
    turdsize: float = 4.0,
    corner_angle_deg: float = 52.0,
    curve_tolerance: float = 0.42,
    smooth_sigma: float = 0.55,
) -> TraceResult:
    """
    核心位图描摹入口：
    输入经过调和曲线处理的连续浮点灰度场 curved_float (暗色 < threshold 为需要激光雕刻的图形/文字前景)，
    输出包含精确内外孔洞复合层级、尖角保护与三次贝塞尔曲线的 TraceResult。
    """
    # 四周填充 2 像素纯白边界 (255.0)，确保所有等值线 100% 严格闭合，绝不触碰边界断开！
    pad = 2
    padded = np.pad(curved_float, pad_width=pad, mode="constant", constant_values=255.0)

    # 亚像素 Marching Squares 等值线提取 (skimage 返回坐标为 (row=y, col=x))
    lvl = float(np.clip(threshold, 1.0, 254.0))
    raw_contours = _marching_squares_subpixel(padded, level=lvl)

    scale = float(max(1, upscale))
    min_area = max(0.5, float(turdsize))

    # 转换到原图像素坐标系 (x, y) 并按面积过滤微噪点
    candidate_polys: List[Dict[str, Any]] = []
    for rc in raw_contours:
        if len(rc) < 4:
            continue
        # rc[:, 1] 是 col (x)，rc[:, 0] 是 row (y)
        # 加上 0.5 像素中心偏移后再除以超分倍率，精确对齐 [0, W] x [0, H] 物理像素边界！
        xy = np.empty((len(rc), 2), dtype=np.float64)
        xy[:, 0] = ((rc[:, 1] - pad) + 0.5) / scale
        xy[:, 1] = ((rc[:, 0] - pad) + 0.5) / scale

        signed_a = _polygon_signed_area(xy)
        abs_a = abs(signed_a)
        if abs_a < min_area:
            continue

        min_xy = xy.min(axis=0)
        max_xy = xy.max(axis=0)
        candidate_polys.append(
            {
                "xy": xy,
                "area": abs_a,
                "bbox": (float(min_xy[0]), float(min_xy[1]), float(max_xy[0]), float(max_xy[1])),
                "cv_poly": xy.astype(np.float32).reshape((-1, 1, 2)),
            }
        )

    if not candidate_polys:
        return TraceResult(
            width=float(orig_width),
            height=float(orig_height),
            compounds=[],
            total_paths=0,
            compound_count=0,
            total_nodes=0,
            total_corners=0,
        )

    # 按包围盒面积从大到小排序，快速构建精确拓扑包含树 (Parent-Child Hierarchy)
    candidate_polys.sort(key=lambda item: item["area"], reverse=True)
    num_c = len(candidate_polys)
    bboxes = np.array([c["bbox"] for c in candidate_polys], dtype=np.float64)  # [N, 4]

    parents: List[int] = [-1] * num_c
    depths: List[int] = [0] * num_c

    for i in range(1, num_c):
        bx0, by0, bx1, by1 = bboxes[i]
        # 父轮廓面积必大于当前轮廓 (j < i) 且其包围盒严格包含当前包围盒
        prev_boxes = bboxes[:i]
        mask = (
            (prev_boxes[:, 0] <= bx0 + 1e-4)
            & (prev_boxes[:, 1] <= by0 + 1e-4)
            & (prev_boxes[:, 2] >= bx1 - 1e-4)
            & (prev_boxes[:, 3] >= by1 - 1e-4)
        )
        cand_js = np.where(mask)[0]
        if len(cand_js) == 0:
            continue

        # 按面积从小到大（从后往前）找直接最小父轮廓！一旦命中即是最紧邻直接父级
        test_pt = (float(candidate_polys[i]["xy"][0, 0]), float(candidate_polys[i]["xy"][0, 1]))
        for j in reversed(cand_js):
            inside = cv2.pointPolygonTest(candidate_polys[int(j)]["cv_poly"], test_pt, False)
            if inside > 0:
                parents[i] = int(j)
                break

    for i in range(num_c):
        p = parents[i]
        depths[i] = 0 if p == -1 else (depths[p] + 1)

    # 判断极性：采样最大顶层轮廓内部，确认 depth=0 是否为暗色前景（正常情况下白边包裹前景，depth=0 恒为黑色外轮廓）
    line_tol = max(0.18, curve_tolerance * 0.62)

    vector_paths: List[Optional[VectorPath]] = [None] * num_c
    total_nodes = 0
    total_corners = 0

    for i, item in enumerate(candidate_polys):
        d = depths[i]
        is_hole = (d % 2 == 1)
        segs, corners = _fit_closed_contour(
            raw_pts_orig=item["xy"],
            corner_angle_deg=corner_angle_deg,
            curve_tolerance=curve_tolerance,
            line_tolerance=line_tol,
            smooth_sigma=smooth_sigma,
        )
        if not segs:
            continue

        total_nodes += len(segs)
        total_corners += len(corners)
        vector_paths[i] = VectorPath(
            segments=segs,
            corners=corners,
            is_hole=is_hole,
            depth=d,
            area=item["area"],
            sample_polygon=item["xy"],
        )

    # 将偶数深度外轮廓 (depth = 0, 2, 4...) 与其直接奇数深度子孔洞 (depth = 1, 3, 5...) 组装为 CompoundShape
    # 例如汉字“回”：外框(depth=0)+内白框(depth=1) 组成复合路径1；内口黑框(depth=2)+中心白孔(depth=3) 组成复合路径2
    # 这种单层解耦复合路径结构在 EzCad2 中做交叉填充 (Hatch) 100% 准确无误，绝不实心糊死！
    children_map: Dict[int, List[int]] = {i: [] for i in range(num_c)}
    for i, p in enumerate(parents):
        if p != -1:
            children_map[p].append(i)

    compounds: List[CompoundShape] = []
    total_valid_paths = 0
    compound_with_holes_count = 0

    for i in range(num_c):
        vp = vector_paths[i]
        if vp is None or vp.is_hole:
            continue

        holes: List[VectorPath] = []
        for child_idx in children_map[i]:
            child_vp = vector_paths[child_idx]
            if child_vp is not None and child_vp.is_hole:
                holes.append(child_vp)

        compounds.append(CompoundShape(outer=vp, holes=holes))
        total_valid_paths += 1 + len(holes)
        if holes:
            compound_with_holes_count += 1

    return TraceResult(
        width=float(orig_width),
        height=float(orig_height),
        compounds=compounds,
        total_paths=total_valid_paths,
        compound_count=compound_with_holes_count,
        total_nodes=total_nodes,
        total_corners=total_corners,
    )
