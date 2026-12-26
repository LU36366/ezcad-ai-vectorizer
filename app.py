"""
EzCad2 激光打标专用 JPG/PNG 转 .AI 智能矢量化工作站 (Web 服务端)
完整复刻并自动化升级 CorelDRAW X4 SP2 传统工艺流：
导入图片 -> 模式(灰度) -> 调整(调和曲线) -> 高精度位图描摹(尖角保护+三次贝塞尔+镂空复合路径) -> 导出 Illustrator 8.0/3.2 (.ai)
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import sys
import time
import uuid
import zipfile
from collections import OrderedDict
from typing import Dict, Any, List, Tuple

from flask import Flask, render_template, request, jsonify, send_file

from core.image_processor import (
    load_image_to_grayscale,
    compute_histogram,
    preprocess_for_tracing,
    encode_gray_to_png_bytes,
)
from core.vectorizer import trace_grayscale_field, TraceResult
from core.exporters import (
    export_to_ezcad_ai,
    export_to_svg,
    export_to_plt,
    export_to_dxf,
)
from core.sample_generator import generate_sample_image


def get_resource_dir() -> str:
    """兼容源码运行与 PyInstaller 独立 EXE 打包后的静态资源路径"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def get_app_base_dir() -> str:
    """获取软件所在真实可写目录（用于自动归档导出的 .AI 文件，随 U 盘/移动目录走）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_export_archive_dir() -> str:
    out_dir = os.path.join(get_app_base_dir(), "导出AI文件")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


RES_DIR = get_resource_dir()
app = Flask(
    __name__,
    template_folder=os.path.join(RES_DIR, "templates"),
    static_folder=os.path.join(RES_DIR, "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 支持最高 64MB 高清大图或批量上传

# 内存 LRU 缓存（保存最近 25 次描摹结果，方便秒级切换导出 .ai / .plt / .dxf / .svg）
JOB_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
MAX_CACHE_JOBS = 25


def _cache_job(job_id: str, payload: Dict[str, Any]) -> None:
    JOB_CACHE[job_id] = payload
    JOB_CACHE.move_to_end(job_id)
    while len(JOB_CACHE) > MAX_CACHE_JOBS:
        JOB_CACHE.popitem(last=False)


def _safe_stem(filename: str) -> str:
    base = os.path.splitext(os.path.basename(filename or "laser_vector"))[0]
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", base).strip(" ._")
    return cleaned or "ezcad2_vector"


def _parse_control_points(raw: Any) -> List[Tuple[float, float]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = None
    if not isinstance(raw, list) or len(raw) < 2:
        # 默认 CorelDRAW 经典文字锐化 S 型调和曲线
        return [(0.0, 0.0), (72.0, 22.0), (182.0, 236.0), (255.0, 255.0)]
    pts: List[Tuple[float, float]] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            pts.append((float(item[0]), float(item[1])))
        elif isinstance(item, dict) and "x" in item and "y" in item:
            pts.append((float(item["x"]), float(item["y"])))
    return pts if len(pts) >= 2 else [(0.0, 0.0), (255.0, 255.0)]


@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({"status": "ok", "app": "LaserTrace_EzCad2_AI_Studio"})


@app.route("/api/open-export-dir", methods=["POST"])
def api_open_export_dir():
    out_dir = get_export_archive_dir()
    try:
        if sys.platform.startswith("win"):
            os.startfile(out_dir)
        return jsonify({"ok": True, "path": out_dir})
    except Exception as exc:
        return jsonify({"error": str(exc), "path": out_dir}), 500


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/sample/<kind>", methods=["GET"])
def api_sample(kind: str):
    img_bytes = generate_sample_image(kind)
    ext = "jpg" if kind == "blurry_jpg" else "png"
    mime = "image/jpeg" if ext == "jpg" else "image/png"
    return send_file(
        io.BytesIO(img_bytes),
        mimetype=mime,
        download_name=f"sample_{kind}.{ext}",
    )


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    """导入图片后第一步：转换为标准灰度图并返回 256 阶直方图，供前端实时调和曲线交互使用。"""
    if "image" not in request.files:
        return jsonify({"error": "未收到图片文件"}), 400

    file_obj = request.files["image"]
    image_bytes = file_obj.read()
    if not image_bytes:
        return jsonify({"error": "图片内容为空"}), 400

    invert = request.form.get("invert", "false").lower() == "true"
    bg_white = request.form.get("bg_white", "true").lower() == "true"

    try:
        gray_u8, (orig_w, orig_h) = load_image_to_grayscale(
            image_bytes=image_bytes,
            bg_white=bg_white,
            invert=invert,
        )
        hist = compute_histogram(gray_u8)
        gray_png = encode_gray_to_png_bytes(gray_u8)
        gray_b64 = base64.b64encode(gray_png).decode("ascii")

        return jsonify(
            {
                "width": orig_w,
                "height": orig_h,
                "histogram": hist,
                "gray_png_base64": f"data:image/png;base64,{gray_b64}",
            }
        )
    except Exception as exc:
        return jsonify({"error": f"图像解析失败: {exc}"}), 400


@app.route("/api/trace", methods=["POST"])
def api_trace():
    """执行完整灰度 -> 调和曲线 -> 亚像素描摹 -> EzCad2 .ai 生成，返回 SVG 预览与统计指标。"""
    if "image" not in request.files:
        return jsonify({"error": "请先上传需要转换的图片"}), 400

    t0 = time.perf_counter()
    file_obj = request.files["image"]
    image_bytes = file_obj.read()
    if not image_bytes:
        return jsonify({"error": "图片文件为空"}), 400

    stem = _safe_stem(file_obj.filename or "ezcad2_artwork")
    control_points = _parse_control_points(request.form.get("control_points"))
    invert = request.form.get("invert", "false").lower() == "true"
    bg_white = request.form.get("bg_white", "true").lower() == "true"
    upscale = int(request.form.get("upscale", 2))
    denoise_strength = float(request.form.get("denoise_strength", 0.35))
    sharpen_amount = float(request.form.get("sharpen_amount", 0.60))

    threshold = float(request.form.get("threshold", 128.0))
    turdsize = float(request.form.get("turdsize", 4.0))
    corner_angle_deg = float(request.form.get("corner_angle_deg", 52.0))
    curve_tolerance = float(request.form.get("curve_tolerance", 0.42))
    smooth_sigma = float(request.form.get("smooth_sigma", 0.55))

    target_width_mm = float(request.form.get("target_width_mm", 50.0))
    ai_version = request.form.get("ai_version", "8.0")
    path_mode = request.form.get("path_mode", "fill")
    combine_all = request.form.get("combine_all", "false").lower() == "true"

    try:
        prep = preprocess_for_tracing(
            image_bytes=image_bytes,
            control_points=control_points,
            invert=invert,
            bg_white=bg_white,
            upscale=upscale,
            denoise_strength=denoise_strength,
            sharpen_amount=sharpen_amount,
        )

        trace: TraceResult = trace_grayscale_field(
            curved_float=prep["curved_float"],
            orig_width=prep["orig_width"],
            orig_height=prep["orig_height"],
            upscale=prep["effective_upscale"],
            threshold=threshold,
            turdsize=turdsize,
            corner_angle_deg=corner_angle_deg,
            curve_tolerance=curve_tolerance,
            smooth_sigma=smooth_sigma,
        )

        ai_content = export_to_ezcad_ai(
            trace=trace,
            target_width_mm=target_width_mm,
            ai_version=ai_version,
            path_mode=path_mode,
            combine_all=combine_all,
            title=stem,
        )
        svg_clean = export_to_svg(trace=trace, target_width_mm=target_width_mm, include_debug_overlay=False)
        svg_debug = export_to_svg(trace=trace, target_width_mm=target_width_mm, include_debug_overlay=True)

        curved_png = encode_gray_to_png_bytes(prep["preview_gray_u8"])
        curved_b64 = base64.b64encode(curved_png).decode("ascii")

        job_id = uuid.uuid4().hex
        _cache_job(
            job_id,
            {
                "stem": stem,
                "trace": trace,
                "ai_content": ai_content,
                "svg_clean": svg_clean,
                "target_width_mm": target_width_mm,
                "ai_version": ai_version,
                "path_mode": path_mode,
                "combine_all": combine_all,
            },
        )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        height_mm = round(target_width_mm * (trace.height / max(1.0, trace.width)), 2)

        # 截取 .ai 文件头尾及核心路径片段用于界面内源码透明审查
        ai_lines = ai_content.splitlines()
        if len(ai_lines) > 110:
            ai_preview = "\n".join(ai_lines[:75] + ["", "% ... [中间矢量路径数据已省略，下载获取完整文件] ...", ""] + ai_lines[-25:])
        else:
            ai_preview = "\n".join(ai_lines)

        return jsonify(
            {
                "job_id": job_id,
                "filename_stem": stem,
                "curved_png_base64": f"data:image/png;base64,{curved_b64}",
                "histogram": prep["histogram"],
                "svg_clean": svg_clean,
                "svg_debug": svg_debug,
                "ai_code_preview": ai_preview,
                "ai_size_kb": round(len(ai_content.encode("utf-8")) / 1024.0, 2),
                "stats": {
                    "orig_width": prep["orig_width"],
                    "orig_height": prep["orig_height"],
                    "width_mm": round(target_width_mm, 2),
                    "height_mm": height_mm,
                    "total_paths": trace.total_paths,
                    "outer_shapes": len(trace.compounds),
                    "compound_holes_groups": trace.compound_count,
                    "total_nodes": trace.total_nodes,
                    "total_corners": trace.total_corners,
                    "elapsed_ms": elapsed_ms,
                    "ai_version": ai_version,
                },
            }
        )
    except Exception as exc:
        return jsonify({"error": f"描摹转换失败: {exc}"}), 500


@app.route("/api/download/<job_id>/<fmt>", methods=["GET"])
def api_download(job_id: str, fmt: str):
    """下载指定格式矢量文件：ai (默认主格式) / plt / dxf / svg"""
    job = JOB_CACHE.get(job_id)
    if not job:
        return jsonify({"error": "转换任务缓存已过期，请重新点击描摹转换"}), 404

    stem = job["stem"]
    trace: TraceResult = job["trace"]
    w_mm = job["target_width_mm"]
    fmt_low = fmt.lower()

    if fmt_low == "ai":
        data = job["ai_content"].encode("utf-8")
        mime = "application/postscript"
        ext = "ai"
    elif fmt_low == "plt":
        data = export_to_plt(trace, target_width_mm=w_mm).encode("utf-8")
        mime = "application/vnd.hp-hpgl"
        ext = "plt"
    elif fmt_low == "dxf":
        data = export_to_dxf(trace, target_width_mm=w_mm).encode("utf-8")
        mime = "application/dxf"
        ext = "dxf"
    elif fmt_low == "svg":
        data = job["svg_clean"].encode("utf-8")
        mime = "image/svg+xml"
        ext = "svg"
    else:
        return jsonify({"error": f"不支持的导出格式: {fmt}"}), 400

    download_filename = f"{stem}_ezcad2.{ext}"
    # 自动同步归档一份到软件旁边的 [导出AI文件] 文件夹，方便直接拖入 EzCad2！
    try:
        archive_path = os.path.join(get_export_archive_dir(), download_filename)
        with open(archive_path, "wb") as af:
            af.write(data)
    except Exception:
        pass

    return send_file(
        io.BytesIO(data),
        mimetype=mime,
        as_attachment=True,
        download_name=download_filename,
    )


@app.route("/api/batch", methods=["POST"])
def api_batch():
    """批量将多张 JPG/PNG 一键按当前调和曲线与描摹参数转换为 EzCad2 .ai 压缩包 (.zip)。"""
    files = request.files.getlist("images")
    if not files:
        return jsonify({"error": "未选择批量图片文件"}), 400

    control_points = _parse_control_points(request.form.get("control_points"))
    invert = request.form.get("invert", "false").lower() == "true"
    bg_white = request.form.get("bg_white", "true").lower() == "true"
    upscale = int(request.form.get("upscale", 2))
    denoise_strength = float(request.form.get("denoise_strength", 0.35))
    sharpen_amount = float(request.form.get("sharpen_amount", 0.60))

    threshold = float(request.form.get("threshold", 128.0))
    turdsize = float(request.form.get("turdsize", 4.0))
    corner_angle_deg = float(request.form.get("corner_angle_deg", 52.0))
    curve_tolerance = float(request.form.get("curve_tolerance", 0.42))
    smooth_sigma = float(request.form.get("smooth_sigma", 0.55))

    target_width_mm = float(request.form.get("target_width_mm", 50.0))
    ai_version = request.form.get("ai_version", "8.0")
    path_mode = request.form.get("path_mode", "fill")
    combine_all = request.form.get("combine_all", "false").lower() == "true"

    zip_buf = io.BytesIO()
    used_names = set()

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, fobj in enumerate(files, start=1):
            raw_bytes = fobj.read()
            if not raw_bytes:
                continue
            stem = _safe_stem(fobj.filename or f"image_{idx}")
            unique_stem = stem
            suffix_n = 2
            while unique_stem.lower() in used_names:
                unique_stem = f"{stem}_{suffix_n}"
                suffix_n += 1
            used_names.add(unique_stem.lower())

            prep = preprocess_for_tracing(
                image_bytes=raw_bytes,
                control_points=control_points,
                invert=invert,
                bg_white=bg_white,
                upscale=upscale,
                denoise_strength=denoise_strength,
                sharpen_amount=sharpen_amount,
            )
            trace = trace_grayscale_field(
                curved_float=prep["curved_float"],
                orig_width=prep["orig_width"],
                orig_height=prep["orig_height"],
                upscale=prep["effective_upscale"],
                threshold=threshold,
                turdsize=turdsize,
                corner_angle_deg=corner_angle_deg,
                curve_tolerance=curve_tolerance,
                smooth_sigma=smooth_sigma,
            )
            ai_text = export_to_ezcad_ai(
                trace=trace,
                target_width_mm=target_width_mm,
                ai_version=ai_version,
                path_mode=path_mode,
                combine_all=combine_all,
                title=unique_stem,
            )
            zf.writestr(f"{unique_stem}_ezcad2.ai", ai_text.encode("utf-8"))

    zip_bytes = zip_buf.getvalue()
    batch_name = f"ezcad2_batch_{int(time.time())}.zip"
    try:
        with open(os.path.join(get_export_archive_dir(), batch_name), "wb") as bf:
            bf.write(zip_bytes)
    except Exception:
        pass

    return send_file(
        io.BytesIO(zip_bytes),
        mimetype="application/zip",
        as_attachment=True,
        download_name="ezcad2_batch_ai_files.zip",
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    print(f"\n========================================================")
    print(f" EzCad2 激光雕刻专用 JPG/PNG -> .AI 智能转换工作站已启动")
    print(f" 请在浏览器打开: http://127.0.0.1:{port}")
    print(f"========================================================\n")
    app.run(host="127.0.0.1", port=port, debug=False, load_dotenv=False)
