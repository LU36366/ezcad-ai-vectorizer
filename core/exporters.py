"""
EzCad2 专用 Adobe Illustrator (.ai) PostScript 矢量导出器（兼容 Illustrator 8.0 / 3.2 规范）
同时支持导出激光打标常用辅助格式：SVG (前端高清预览与节点透视)、PLT (HPGL 绘图仪格式)、DXF (AutoCAD R14 闭合多段线)

关键工业细节：
1. EzCad2 仅支持基于 PostScript 的传统 .ai 格式（Illustrator 3.2 ~ 8.0），不支持 AI9+ PDF 内核格式。
2. 坐标系翻转：PostScript 原点在左下角 (+Y 向上)，必须执行 y_ps = (H - y_img) * scale，确保文字导入 EzCad2 不上下颠倒！
3. 镂空文字防糊死：所有带内孔的字（如 O, A, B, 8, 回, 国, 品）严格使用 *u ... *U 复合路径包裹，
   且强制外轮廓为逆时针 (CCW)、内孔为顺时针 (CW)，同时兼容非零环绕规则 (0 Xr) 与奇偶规则 (1 Xr)！
"""

from __future__ import annotations

import datetime
import math
from typing import List, Tuple
import numpy as np

from .vectorizer import TraceResult, VectorPath, Segment, CompoundShape

# 1 毫米 = 72 / 25.4 PostScript 点 (pt)
MM_TO_PT = 72.0 / 25.4
MM_TO_HPGL = 40.0  # 标准 HPGL 1 mm = 40 plotter units (0.025 mm/unit)


def _sample_path_points_ps(segments: List[Segment], height_img: float, scale: float) -> List[Tuple[float, float]]:
    """采样 PostScript 坐标系下的多边形顶点，用于精确判定顺逆时针环绕方向与细分导出。"""
    pts: List[Tuple[float, float]] = []
    for seg in segments:
        if seg.kind == "L":
            x = seg.p0[0] * scale
            y = (height_img - seg.p0[1]) * scale
            pts.append((x, y))
        else:
            # 细分三次贝塞尔曲线
            p0 = seg.p0
            p1 = seg.p1 or seg.p0
            p2 = seg.p2 or seg.p3
            p3 = seg.p3
            for k in range(6):
                t = k / 6.0
                om = 1.0 - t
                bx = (om**3) * p0[0] + 3 * (om**2) * t * p1[0] + 3 * om * (t**2) * p2[0] + (t**3) * p3[0]
                by = (om**3) * p0[1] + 3 * (om**2) * t * p1[1] + 3 * om * (t**2) * p2[1] + (t**3) * p3[1]
                pts.append((bx * scale, (height_img - by) * scale))
    return pts


def _signed_area_2d(pts: List[Tuple[float, float]]) -> float:
    """标准笛卡尔/PostScript 坐标系 (+Y向上) 有向面积：CCW > 0，CW < 0。"""
    n = len(pts)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _reverse_segments(segments: List[Segment]) -> List[Segment]:
    """精确反转一条闭合三次贝塞尔/直线路径的方向，几何形状 100% 不变。"""
    rev: List[Segment] = []
    for seg in reversed(segments):
        if seg.kind == "L":
            rev.append(Segment(kind="L", p0=seg.p3, p3=seg.p0))
        else:
            rev.append(
                Segment(
                    kind="C",
                    p0=seg.p3,
                    p1=seg.p2,
                    p2=seg.p1,
                    p3=seg.p0,
                )
            )
    return rev


def _orient_segments_for_ps(
    segments: List[Segment],
    height_img: float,
    scale: float,
    want_ccw: bool,
) -> List[Segment]:
    """强制设定 PostScript 坐标系下的路径环绕方向（外轮廓 CCW，内孔洞 CW）。"""
    pts = _sample_path_points_ps(segments, height_img, scale)
    area = _signed_area_2d(pts)
    is_ccw = area > 0.0
    if is_ccw != want_ccw:
        return _reverse_segments(segments)
    return segments


def _format_ai_subpath(
    segments: List[Segment],
    height_img: float,
    scale: float,
    render_op: str = "f",
) -> List[str]:
    """生成单个闭合子路径的 Adobe Illustrator PostScript 指令序列。"""
    if not segments:
        return []

    lines: List[str] = []
    sx = segments[0].p0[0] * scale
    sy = (height_img - segments[0].p0[1]) * scale
    lines.append(f"{sx:.4f} {sy:.4f} m")

    for seg in segments:
        ex = seg.p3[0] * scale
        ey = (height_img - seg.p3[1]) * scale
        if seg.kind == "L":
            lines.append(f"{ex:.4f} {ey:.4f} l")
        else:
            p1 = seg.p1 or seg.p0
            p2 = seg.p2 or seg.p3
            c1x = p1[0] * scale
            c1y = (height_img - p1[1]) * scale
            c2x = p2[0] * scale
            c2y = (height_img - p2[1]) * scale
            lines.append(f"{c1x:.4f} {c1y:.4f} {c2x:.4f} {c2y:.4f} {ex:.4f} {ey:.4f} c")

    # 小写 f = 闭合并填充路径；小写 s = 闭合并描边路径；小写 b = 闭合并填充+描边
    lines.append(render_op)
    return lines


def export_to_ezcad_ai(
    trace: TraceResult,
    target_width_mm: float = 50.0,
    ai_version: str = "8.0",
    path_mode: str = "fill",  # "fill" -> 'f' (同 CorelDRAW 描摹默认), "stroke" -> 's', "both" -> 'b'
    combine_all: bool = False,
    title: str = "EzCad2_Vector_Artwork",
) -> str:
    """
    导出 EzCad2 原生兼容的 Adobe Illustrator 8.0 / 3.2 PostScript (.ai) 文本文件内容。
    同时内嵌标准 PostScript 兼容宏定义字典，使得不仅 EzCad2、CorelDRAW、Adobe Illustrator 可直接编辑，
    Ghostscript / 各类矢量查看器也可直接解析渲染！
    """
    if trace.width <= 0 or trace.height <= 0:
        raise ValueError("无效的图像尺寸")

    width_mm = max(1.0, float(target_width_mm))
    width_pt = width_mm * MM_TO_PT
    scale = width_pt / trace.width
    height_pt = trace.height * scale

    bbox_w = int(math.ceil(width_pt))
    bbox_h = int(math.ceil(height_pt))
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    render_op = {"fill": "f", "stroke": "s", "both": "b"}.get(path_mode, "f")
    is_v8 = (ai_version != "3.2")
    creator_ver = "8.0" if is_v8 else "3.2"

    out: List[str] = [
        "%!PS-Adobe-3.0",
        f"%%Creator: Adobe Illustrator(TM) {creator_ver}",
    ]
    if is_v8:
        out.append("%%AI8_CreatorVersion: 8.0")
    out.extend(
        [
            "%%For: (EzCad2 Laser Engraving System)",
            f"%%Title: ({title}.ai)",
            f"%%CreationDate: ({now_str})",
            f"%%BoundingBox: 0 0 {bbox_w} {bbox_h}",
            f"%%HiResBoundingBox: 0.0000 0.0000 {width_pt:.4f} {height_pt:.4f}",
            "%%DocumentProcessColors: Black",
            "%%DocumentSuppliedResources: procset Adobe_IllustratorA_AI3 1.0 1",
        ]
    )
    if is_v8:
        out.extend(
            [
                "%AI5_FileFormat 3",
                "%AI3_ColorUsage: Black&White",
                f"%AI5_ArtSize: {width_pt:.4f} {height_pt:.4f}",
                "%AI5_RulerUnits: 1",  # 1 = millimeters in Illustrator
            ]
        )
    else:
        out.append("%AI3_ColorUsage: Black&White")

    out.extend(
        [
            f"%AI3_TemplateBox: {width_pt/2:.4f} {height_pt/2:.4f} {width_pt/2:.4f} {height_pt/2:.4f}",
            f"%AI3_TileBox: 0 0 {width_pt:.4f} {height_pt:.4f}",
            "%%EndComments",
            "%%BeginProlog",
            "%%BeginResource: procset Adobe_IllustratorA_AI3 1.0 1",
            "%%Title: (Adobe Illustrator (R) Version 3.0 Abbreviated Prolog)",
            "%%Version: 1.0 1",
            "%%CreationDate: (01/01/1999) ()",
            "%%Copyright: ((C) 1987-1998 Adobe Systems Incorporated All Rights Reserved)",
            "userdict /Adobe_IllustratorA_AI3 72 dict dup begin put",
            "/_cp false def",
            "/_xr 0 def",
            "/initialize { Adobe_IllustratorA_AI3 begin } bind def",
            "/terminate { end } bind def",
            "/u { } bind def",
            "/U { } bind def",
            "/*u { /_cp true def newpath } bind def",
            "/*U { /_cp false def _xr 1 eq { eofill } { fill } ifelse } bind def",
            "/Xr { /_xr exch def } bind def",
            "/O { pop } bind def",
            "/R { pop } bind def",
            "/g { setgray } bind def",
            "/G { setgray } bind def",
            "/k { 4 { pop } repeat 0 setgray } bind def",
            "/K { 4 { pop } repeat 0 setgray } bind def",
            "/i { dup 0 eq { pop 1 } if setflat } bind def",
            "/J { setlinecap } bind def",
            "/j { setlinejoin } bind def",
            "/w { setlinewidth } bind def",
            "/M { setmiterlimit } bind def",
            "/d { setdash } bind def",
            "/Lb { 11 { pop } repeat } bind def",
            "/LB { } bind def",
            "/Ln { pop } bind def",
            "/m { _cp not { newpath } if moveto } bind def",
            "/l { lineto } bind def",
            "/L { lineto } bind def",
            "/c { curveto } bind def",
            "/C { curveto } bind def",
            "/v { currentpoint 6 2 roll curveto } bind def",
            "/V { currentpoint 6 2 roll curveto } bind def",
            "/y { 2 copy curveto } bind def",
            "/Y { 2 copy curveto } bind def",
            "/h { closepath } bind def",
            "/H { } bind def",
            "/n { _cp { closepath } { newpath } ifelse } bind def",
            "/N { _cp not { newpath } if } bind def",
            "/f { closepath _cp not { _xr 1 eq { eofill } { fill } ifelse } if } bind def",
            "/F { _cp not { _xr 1 eq { eofill } { fill } ifelse } if } bind def",
            "/s { closepath _cp not { stroke } if } bind def",
            "/S { _cp not { stroke } if } bind def",
            "/b { closepath _cp not { gsave _xr 1 eq { eofill } { fill } ifelse grestore stroke } if } bind def",
            "/B { _cp not { gsave _xr 1 eq { eofill } { fill } ifelse grestore stroke } if } bind def",
            "end",
            "%%EndResource",
            "%%EndProlog",
            "%%BeginSetup",
            "Adobe_IllustratorA_AI3 /initialize get exec",
            "%%EndSetup",
        ]
    )

    if is_v8:
        out.extend(
            [
                "%AI5_BeginLayer",
                "1 1 1 1 0 0 0 79 128 255 Lb",
                "(Layer 1) Ln",
            ]
        )

    # 初始化默认画笔与纯黑填充状态
    out.extend(
        [
            "0 A" if not is_v8 else "% Graphics State",
            "0 O",
            "0 R",
            "0 g",
            "0 G",
            "0 i",
            "0 J 0 j 0.25 w 4 M []0 d",
            "0 Xr",
        ]
    )
    # AI3/8 锁定标记清理：保留标准图形状态操作符（去掉未定义的 A 若存在）
    if out[-8] == "0 A":
        out.pop(-8)

    if combine_all and trace.compounds:
        # 全图结合为单一复合路径（等效于 CorelDRAW 全选后 Ctrl+L 结合）
        out.append("*u")
        out.append("0 Xr")
        for comp in trace.compounds:
            outer_segs = _orient_segments_for_ps(comp.outer.segments, trace.height, scale, want_ccw=True)
            out.append("0 O")
            out.append("0 g")
            out.extend(_format_ai_subpath(outer_segs, trace.height, scale, render_op=render_op))
            for hole in comp.holes:
                hole_segs = _orient_segments_for_ps(hole.segments, trace.height, scale, want_ccw=False)
                out.append("0 O")
                out.append("0 g")
                out.extend(_format_ai_subpath(hole_segs, trace.height, scale, render_op=render_op))
        out.append("*U")
    else:
        # 按独立汉字/字母部件输出复合路径（推荐：EzCad2 分部件填充雕刻速度更快、不跨字粘连）
        for comp in trace.compounds:
            outer_segs = _orient_segments_for_ps(comp.outer.segments, trace.height, scale, want_ccw=True)
            if comp.holes:
                out.append("*u")
                out.append("0 Xr")
                out.append("0 O")
                out.append("0 g")
                out.extend(_format_ai_subpath(outer_segs, trace.height, scale, render_op=render_op))
                for hole in comp.holes:
                    hole_segs = _orient_segments_for_ps(hole.segments, trace.height, scale, want_ccw=False)
                    out.append("0 O")
                    out.append("0 g")
                    out.extend(_format_ai_subpath(hole_segs, trace.height, scale, render_op=render_op))
                out.append("*U")
            else:
                out.append("0 Xr")
                out.append("0 O")
                out.append("0 g")
                out.extend(_format_ai_subpath(outer_segs, trace.height, scale, render_op=render_op))

    if is_v8:
        out.extend(
            [
                "LB",
                "%AI5_EndLayer--",
            ]
        )

    out.extend(
        [
            "%%PageTrailer",
            "gsave annotatepage grestore showpage",
            "%%Trailer",
            "Adobe_IllustratorA_AI3 /terminate get exec",
            "%%EOF",
            "",
        ]
    )

    # 使用 CRLF 换行（Windows 32-bit EzCad2 C++ 文本流读取器最稳妥的行尾格式）
    return "\r\n".join(out)


def _segments_to_svg_d(segments: List[Segment]) -> str:
    if not segments:
        return ""
    parts = [f"M {segments[0].p0[0]:.3f} {segments[0].p0[1]:.3f}"]
    for seg in segments:
        if seg.kind == "L":
            parts.append(f"L {seg.p3[0]:.3f} {seg.p3[1]:.3f}")
        else:
            p1 = seg.p1 or seg.p0
            p2 = seg.p2 or seg.p3
            parts.append(
                f"C {p1[0]:.3f} {p1[1]:.3f}, {p2[0]:.3f} {p2[1]:.3f}, {seg.p3[0]:.3f} {seg.p3[1]:.3f}"
            )
    parts.append("Z")
    return " ".join(parts)


def export_to_svg(
    trace: TraceResult,
    target_width_mm: float = 50.0,
    include_debug_overlay: bool = False,
) -> str:
    """生成高清 SVG（用于网页端实时交互式缩放预览、镂空检查与节点透视）。"""
    width_mm = max(1.0, float(target_width_mm))
    height_mm = width_mm * (trace.height / max(1.0, trace.width))

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {trace.width:.2f} {trace.height:.2f}" '
        f'width="{width_mm:.3f}mm" height="{height_mm:.3f}mm">',
        '  <g id="laser-artwork" fill="#111827" stroke="none" fill-rule="evenodd">',
    ]

    for idx, comp in enumerate(trace.compounds):
        d_parts = [_segments_to_svg_d(comp.outer.segments)]
        for hole in comp.holes:
            d_parts.append(_segments_to_svg_d(hole.segments))
        full_d = " ".join(d_parts)
        lines.append(f'    <path id="shape-{idx}" d="{full_d}" />')

    lines.append("  </g>")

    if include_debug_overlay:
        r_base = max(0.8, min(trace.width, trace.height) * 0.0032)
        sw = max(0.35, r_base * 0.42)
        lines.append(f'  <g id="debug-contours" fill="none" stroke-width="{sw:.3f}">')
        for comp in trace.compounds:
            lines.append(f'    <path d="{_segments_to_svg_d(comp.outer.segments)}" stroke="#10b981" />')
            for hole in comp.holes:
                lines.append(f'    <path d="{_segments_to_svg_d(hole.segments)}" stroke="#f43f5e" stroke-dasharray="{sw*3:.2f} {sw*2:.2f}" />')
        lines.append("  </g>")

        # 绘制节点（平滑锚点为青绿色圆点，保护尖角为亮琥珀色方块）
        lines.append('  <g id="debug-nodes">')
        for comp in trace.compounds:
            all_vps = [comp.outer] + comp.holes
            for vp in all_vps:
                corner_set = {(round(cx, 2), round(cy, 2)) for cx, cy in vp.corners}
                for seg in vp.segments:
                    key = (round(seg.p0[0], 2), round(seg.p0[1], 2))
                    if key in corner_set:
                        s = r_base * 1.9
                        lines.append(
                            f'    <rect x="{seg.p0[0]-s/2:.3f}" y="{seg.p0[1]-s/2:.3f}" width="{s:.3f}" height="{s:.3f}" fill="#f59e0b" stroke="#ffffff" stroke-width="{sw*0.5:.3f}" />'
                        )
                    else:
                        lines.append(
                            f'    <circle cx="{seg.p0[0]:.3f}" cy="{seg.p0[1]:.3f}" r="{r_base:.3f}" fill="#06b6d4" />'
                        )
        lines.append("  </g>")

    lines.append("</svg>")
    return "\n".join(lines)


def _flatten_segments_for_cad(
    segments: List[Segment],
    height_img: float,
    scale: float,
    chord_steps: int = 10,
) -> List[Tuple[float, float]]:
    """将三次贝塞尔曲线按自适应弦长细分为高精度坐标序列，用于 PLT / DXF 导出。"""
    pts: List[Tuple[float, float]] = []
    for seg in segments:
        if seg.kind == "L":
            pts.append((seg.p0[0] * scale, (height_img - seg.p0[1]) * scale))
        else:
            p0 = seg.p0
            p1 = seg.p1 or seg.p0
            p2 = seg.p2 or seg.p3
            p3 = seg.p3
            approx_len = math.hypot(p3[0] - p0[0], p3[1] - p0[1]) * scale
            steps = max(4, min(24, int(max(chord_steps, approx_len * 2.5))))
            for k in range(steps):
                t = k / float(steps)
                om = 1.0 - t
                bx = (om**3) * p0[0] + 3 * (om**2) * t * p1[0] + 3 * om * (t**2) * p2[0] + (t**3) * p3[0]
                by = (om**3) * p0[1] + 3 * (om**2) * t * p1[1] + 3 * om * (t**2) * p2[1] + (t**3) * p3[1]
                pts.append((bx * scale, (height_img - by) * scale))
    return pts


def export_to_plt(trace: TraceResult, target_width_mm: float = 50.0) -> str:
    """导出 EzCad2 极高兼容性的 HPGL (.plt) 激光打标格式（1 mm = 40 PLT 单位）。"""
    width_mm = max(1.0, float(target_width_mm))
    scale_hpgl = (width_mm * MM_TO_HPGL) / max(1.0, trace.width)

    cmds: List[str] = ["IN;", "SP1;"]
    for comp in trace.compounds:
        outer_segs = _orient_segments_for_ps(comp.outer.segments, trace.height, 1.0, want_ccw=True)
        paths_to_write = [outer_segs] + [
            _orient_segments_for_ps(h.segments, trace.height, 1.0, want_ccw=False) for h in comp.holes
        ]
        for segs in paths_to_write:
            pts = _flatten_segments_for_cad(segs, trace.height, scale_hpgl, chord_steps=10)
            if len(pts) < 3:
                continue
            x0, y0 = int(round(pts[0][0])), int(round(pts[0][1]))
            cmds.append(f"PU{x0},{y0};")
            coords_str = ",".join(f"{int(round(px))},{int(round(py))}" for px, py in pts[1:])
            cmds.append(f"PD{coords_str},{x0},{y0};")

    cmds.extend(["PU0,0;", "SP0;"])
    return "\r\n".join(cmds)


def export_to_dxf(trace: TraceResult, target_width_mm: float = 50.0) -> str:
    """导出 AutoCAD R12/R14 兼容闭合 POLYLINE (.dxf) 文件（单位：毫米 mm，EzCad2 原生支持）。"""
    width_mm = max(1.0, float(target_width_mm))
    scale_mm = width_mm / max(1.0, trace.width)
    height_mm = trace.height * scale_mm

    lines: List[str] = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$ACADVER",
        "1", "AC1009",  # AutoCAD R12 DXF — EzCad2 兼容性最强的工业标准版本
        "9", "$EXTMIN",
        "10", "0.0",
        "20", "0.0",
        "9", "$EXTMAX",
        "10", f"{width_mm:.4f}",
        "20", f"{height_mm:.4f}",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
    ]

    for comp in trace.compounds:
        outer_segs = _orient_segments_for_ps(comp.outer.segments, trace.height, 1.0, want_ccw=True)
        paths_to_write = [outer_segs] + [
            _orient_segments_for_ps(h.segments, trace.height, 1.0, want_ccw=False) for h in comp.holes
        ]
        for segs in paths_to_write:
            pts = _flatten_segments_for_cad(segs, trace.height, scale_mm, chord_steps=10)
            if len(pts) < 3:
                continue
            lines.extend([
                "0", "POLYLINE",
                "8", "0",
                "66", "1",
                "70", "1",  # 1 = 严格闭合多段线 (Closed Polyline)
            ])
            for px, py in pts:
                lines.extend([
                    "0", "VERTEX",
                    "8", "0",
                    "10", f"{px:.4f}",
                    "20", f"{py:.4f}",
                ])
            lines.extend(["0", "SEQEND"])

    lines.extend(["0", "ENDSEC", "0", "EOF", ""])
    return "\r\n".join(lines)
