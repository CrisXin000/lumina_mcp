"""stdio MCP server wrapping a local Lumina Studio FastAPI."""

from __future__ import annotations

import logging
import sys
from typing import Any

from mcp.server import MCPServer

from lumina_studio_mcp import LUMINA_API_REF, __version__
from lumina_studio_mcp.client import LuminaAPIError, LuminaClient, maybe_download, resolve_base_url
from lumina_studio_mcp.color_scheme import attach_api_mapping, build_color_scheme
from lumina_studio_mcp.constants import (
    CALIBRATION_COLOR_MODES,
    COLOR_MODES,
    MODELING_MODES,
    SOURCE_KINDS,
    STRUCTURE_MODES,
)

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
log = logging.getLogger("lumina_studio_mcp")

INSTRUCTIONS = f"""Lumina Studio MCP（v{__version__}）：通过 HTTP 调用本机已运行的 Lumina Studio FastAPI。
默认地址 http://127.0.0.1:8000，可用 LUMINA_API_BASE_URL 覆盖。
接口对照官方仓库 lumina-layer-studio/Lumina-Layers@{LUMINA_API_REF} 的源码路由。
使用前必须先在 Lumina Studio 仓库根目录启动：python api_server.py。
典型流程：lumina_suggest_color_scheme（可选，先看拼色）→ lumina_list_luts → lumina_convert_preview（得到 session_id）→ 可选替换/合并颜色 → lumina_convert_generate（需要 session_id，并在 params 中带上与预览一致的 lut 选择字段）。
文件类工具接受本机路径。不要在 API 未启动时假设生成已成功。
lumina_suggest_color_scheme 只根据本地图像给出拼色方案；API 在线时才对照 LUT 和已保存耗材。它不调用 preview / generate，API 连不上时也不会假装预览成功。
颜色模式官方取值：{', '.join(COLOR_MODES)}。
校准/提取颜色模式：{', '.join(CALIBRATION_COLOR_MODES)}。
建模模式：{', '.join(MODELING_MODES)}。结构模式：{', '.join(STRUCTURE_MODES)}。
LUT 源类型 source_kind：{', '.join(SOURCE_KINDS)}。
"""

mcp = MCPServer(
    "lumina-studio",
    instructions=INSTRUCTIONS,
)


def _client() -> LuminaClient:
    return LuminaClient()


def _ok(data: Any) -> dict[str, Any]:
    if isinstance(data, dict) and data.get("ok") is False:
        return data
    if isinstance(data, dict):
        return {"ok": True, **data}
    return {"ok": True, "result": data}


def _call(fn, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return _ok(fn(*args, **kwargs))
    except LuminaAPIError as exc:
        log.warning("Lumina API error: %s", exc)
        return exc.as_dict()


def _merge_params(*parts: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for part in parts:
        if not part:
            continue
        for key, value in part.items():
            if value is not None:
                merged[key] = value
    return merged


# ---------------------------------------------------------------------------
# Health / system
# ---------------------------------------------------------------------------


@mcp.tool()
def lumina_health() -> dict[str, Any]:
    """检查本机 Lumina Studio API 是否在运行（GET /api/health）。

    服务未启动时会明确提示先运行 python api_server.py。
    """

    def _run() -> dict[str, Any]:
        with _client() as client:
            data = client.health()
            if isinstance(data, dict):
                data = dict(data)
                data["api_base_url"] = client.base_url
            return data

    return _call(_run)


@mcp.tool()
def lumina_list_printers() -> dict[str, Any]:
    """列出已配置打印机（GET /api/system/printers）。生成 3MF 时可用于填写 printer_id。"""

    def _run() -> Any:
        with _client() as client:
            return client.list_printers()

    return _call(_run)


@mcp.tool()
def lumina_get_settings() -> dict[str, Any]:
    """读取 Lumina Studio 用户设置（GET /api/system/settings）。"""

    def _run() -> Any:
        with _client() as client:
            return client.get_settings()

    return _call(_run)


@mcp.tool()
def lumina_save_settings(
    settings: dict[str, Any],
    merge: bool = True,
) -> dict[str, Any]:
    """保存用户设置（POST /api/system/settings）。字段名与官方 UserSettings 一致。

    官方接口提交的是完整设置对象；缺省字段会被服务端填成默认值。
    默认 merge=true：先 GET 当前设置再合并写入，避免只改一项时冲掉其余配置。
    设 merge=false 则只发送你提供的 settings（未给的字段走官方默认值）。
    """

    def _run() -> Any:
        payload = dict(settings)
        with _client() as client:
            if merge:
                current = client.get_settings()
                existing = current.get("settings") if isinstance(current, dict) else None
                if isinstance(existing, dict):
                    merged = dict(existing)
                    merged.update(payload)
                    payload = merged
            return client.save_settings(payload)

    return _call(_run)


# ---------------------------------------------------------------------------
# LUT
# ---------------------------------------------------------------------------


@mcp.tool()
def lumina_list_luts() -> dict[str, Any]:
    """列出本机可用 LUT 预设（GET /api/lut/list）。返回 name / color_mode / path。

    预览和生成时用返回的 name 作为 lut_name（source_kind=legacy_single）。
    没有单独的“选择 LUT”接口，选择是通过后续请求的 lut_name / source_kind 等官方字段完成的。
    """

    def _run() -> Any:
        with _client() as client:
            return client.list_luts()

    return _call(_run)


@mcp.tool()
def lumina_get_lut_catalog() -> dict[str, Any]:
    """获取 LUT 源目录，含经典 LUT 与原生 bundle 分组（GET /api/lut/catalog）。

    选择 native_bundle 时需要其中的 material_type、vendor、db_names。
    """

    def _run() -> Any:
        with _client() as client:
            return client.lut_catalog()

    return _call(_run)


@mcp.tool()
def lumina_get_lut_info(lut_name: str) -> dict[str, Any]:
    """查询指定 LUT 的颜色模式和颜色数量（GET /api/lut/{lut_name}/info）。"""

    def _run() -> Any:
        with _client() as client:
            return client.lut_info(lut_name)

    return _call(_run)


@mcp.tool()
def lumina_get_lut_colors(lut_name: str, session_id: str | None = None) -> dict[str, Any]:
    """列出 LUT 中的颜色（GET /api/lut/{lut_name}/colors）。

    若提供 session_id，则使用该预览会话中的 LUT 路径。
    """

    def _run() -> Any:
        with _client() as client:
            return client.lut_colors(lut_name, session_id=session_id)

    return _call(_run)


@mcp.tool()
def lumina_upload_lut(file_path: str) -> dict[str, Any]:
    """上传本地 LUT 文件到 Custom 目录（POST /api/lut/upload）。

    file_path 为本机路径，支持 .npy / .json / .npz。
    """

    def _run() -> Any:
        with _client() as client:
            return client.upload_lut(file_path)

    return _call(_run)


@mcp.tool()
def lumina_merge_luts(
    primary_name: str,
    secondary_names: list[str],
    dedup_threshold: float = 3.0,
) -> dict[str, Any]:
    """合并多个 LUT（POST /api/lut/merge）。字段与官方 MergeRequest 一致。

    primary_name：主 LUT 显示名称（须为 6 色或 8 色）。
    secondary_names：辅助 LUT 显示名称列表。
    dedup_threshold：Delta-E 去重阈值，默认 3.0（0–20）。
    """

    def _run() -> Any:
        with _client() as client:
            return client.merge_luts(
                {
                    "primary_name": primary_name,
                    "secondary_names": secondary_names,
                    "dedup_threshold": dedup_threshold,
                }
            )

    return _call(_run)


@mcp.tool()
def lumina_compare_luts(
    lut_a_name: str,
    lut_b_name: str,
    top_n: int = 10,
) -> dict[str, Any]:
    """按共享配方比较两个 LUT（POST /api/lut/compare）。字段与官方 CompareRequest 一致。"""

    def _run() -> Any:
        with _client() as client:
            return client.compare_luts(
                {
                    "lut_a_name": lut_a_name,
                    "lut_b_name": lut_b_name,
                    "top_n": top_n,
                }
            )

    return _call(_run)


# ---------------------------------------------------------------------------
# Color scheme
# ---------------------------------------------------------------------------


@mcp.tool()
def lumina_suggest_color_scheme(
    image_path: str,
    max_colors: int = 6,
    color_mode: str | None = None,
) -> dict[str, Any]:
    """根据一张本地图像给出 Lumina 多色 FDM 拼色方案。

    读取 image_path（png / jpeg / webp / gif / bmp / tiff），给出建议色数、
    每个颜色的 hex 与名称、主色或点缀等角色、大致位置，以及推荐的官方 color_mode
    和这些颜色落在哪些材料槽上。

    这不是校准板提取，也不调用 preview 或 generate。Lumina 没有“照片直接出拼色”
    的接口；画面颜色在本地归纳。若本机 API 可连接，再用已有接口对照 LUT 与已保存耗材：
    GET /api/lut/list、GET /api/lut/catalog、GET /api/lut/{lut_name}/info、
    GET /api/extractor/gradient-card-materials。
    API 未启动时仍返回方案，并写明连不上，不会假装预览或生成已经成功。

    max_colors：返回的画面色数量上限，1–8，默认 6。它不改变 color_mode 判断。
    color_mode：可选。留空则自动选择；若填写，必须是官方颜色模式（含可规范化的别名）。
    """

    def _run() -> dict[str, Any]:
        scheme = build_color_scheme(
            image_path,
            max_colors=max_colors,
            color_mode=color_mode,
        )
        with _client() as client:
            scheme["api"] = attach_api_mapping(client, scheme)
        return scheme

    return _call(_run)


# ---------------------------------------------------------------------------
# Convert
# ---------------------------------------------------------------------------


@mcp.tool()
def lumina_convert_preview(
    image_path: str,
    source_kind: str = "legacy_single",
    lut_name: str | None = None,
    lut_names: list[str] | None = None,
    material_type: str | None = None,
    vendor: str | None = None,
    db_names: list[str] | None = None,
    target_width_mm: float = 60.0,
    color_mode: str = "4-Color (RYBW)",
    modeling_mode: str = "high-fidelity",
    quantize_colors: int = 48,
    enable_cleanup: bool = True,
    material_source: str = "lut",
    selected_materials: list[str] | None = None,
    extra: dict[str, Any] | None = None,
    project_lut_path: str | None = None,
    project_materials_path: str | None = None,
    project_editor_path: str | None = None,
    include_contours: bool = False,
    save_preview_path: str | None = None,
) -> dict[str, Any]:
    """对本地图像做颜色匹配预览（POST /api/convert/preview，multipart）。

    image_path：本机图像或 SVG 路径。LUT 选择使用官方字段 source_kind / lut_name 等。
    成功后务必保存返回的 session_id，后续生成 3MF、替换颜色都依赖它。
    extra：其他官方表单字段（如 color_layers、layer_height_mm、enable_outline、
    hue_weight、material_dynamic_layer_count_enabled 等），名称必须与官方一致。
    默认省略体积较大的 contours；需要时设 include_contours=true。
    可选 save_preview_path：把 preview_url 下载到本地。
    """

    def _run() -> Any:
        fields = _merge_params(
            {
                "source_kind": source_kind,
                "lut_name": lut_name,
                "lut_names": lut_names,
                "material_type": material_type,
                "vendor": vendor,
                "db_names": db_names,
                "target_width_mm": target_width_mm,
                "color_mode": color_mode,
                "modeling_mode": modeling_mode,
                "quantize_colors": quantize_colors,
                "enable_cleanup": enable_cleanup,
                "material_source": material_source,
                "selected_materials": selected_materials,
            },
            extra,
        )
        with _client() as client:
            result = client.convert_preview(
                image_path,
                fields,
                project_lut=project_lut_path,
                project_materials=project_materials_path,
                project_editor=project_editor_path,
            )
            if isinstance(result, dict) and not include_contours and "contours" in result:
                result = dict(result)
                result.pop("contours", None)
                result["contours_omitted"] = True
            return maybe_download(client, result, save_preview_path, ("preview_url",))

    return _call(_run)


@mcp.tool()
def lumina_convert_generate(
    session_id: str,
    params: dict[str, Any] | None = None,
    source_kind: str | None = None,
    lut_name: str | None = None,
    lut_names: list[str] | None = None,
    material_type: str | None = None,
    vendor: str | None = None,
    db_names: list[str] | None = None,
    target_width_mm: float | None = None,
    color_mode: str | None = None,
    modeling_mode: str | None = None,
    preserve_upload_filename_for_3mf: bool = False,
    save_path: str | None = None,
) -> dict[str, Any]:
    """根据已有预览会话生成可打印 3MF（POST /api/convert/generate，JSON）。

    必须先调用 lumina_convert_preview 得到 session_id；接口不会重新上传图像。
    请求体官方字段：session_id、params（ConvertGenerateRequest）、
    preserve_upload_filename_for_3mf。
    params 必须包含有效的 LUT 源选择（legacy_single 需要 lut_name；
    legacy_multi 需要 lut_names；native_bundle 需要 material_type、vendor、db_names），
    应与预览时一致。常用字段也可直接作为本工具参数传入，会合并进 params。
    可选 save_path：把返回的 download_url 下载到本地文件或目录。
    """

    def _run() -> Any:
        merged = _merge_params(
            params,
            {
                "source_kind": source_kind,
                "lut_name": lut_name,
                "lut_names": lut_names,
                "material_type": material_type,
                "vendor": vendor,
                "db_names": db_names,
                "target_width_mm": target_width_mm,
                "color_mode": color_mode,
                "modeling_mode": modeling_mode,
            },
        )
        body = {
            "session_id": session_id,
            "params": merged,
            "preserve_upload_filename_for_3mf": preserve_upload_filename_for_3mf,
        }
        with _client() as client:
            result = client.convert_generate(body)
            return maybe_download(client, result, save_path, ("download_url",))

    return _call(_run)


@mcp.tool()
def lumina_convert_batch(
    image_paths: list[str],
    source_kind: str = "legacy_single",
    lut_name: str | None = None,
    lut_names: list[str] | None = None,
    material_type: str | None = None,
    vendor: str | None = None,
    db_names: list[str] | None = None,
    target_width_mm: float = 60.0,
    color_mode: str = "4-Color (RYBW)",
    modeling_mode: str = "high-fidelity",
    spacer_thick: float = 1.2,
    structure_mode: str = "Double-sided",
    printer_id: str = "bambu-h2d",
    slicer: str = "BambuStudio",
    nozzle_size: str = "0.4",
    extra: dict[str, Any] | None = None,
    project_lut_path: str | None = None,
    project_materials_path: str | None = None,
    save_path: str | None = None,
) -> dict[str, Any]:
    """批量转换多张本地图像（POST /api/convert/batch，multipart）。

    image_paths：本机图像路径列表，对应官方表单字段 images。
    共享参数字段名与官方 ConvertGenerateRequest / 批量表单一致。
    extra 可传入其余官方表单字段。可选 save_path 下载返回的 download_url（通常是打包结果）。
    """

    def _run() -> Any:
        fields = _merge_params(
            {
                "source_kind": source_kind,
                "lut_name": lut_name,
                "lut_names": lut_names,
                "material_type": material_type,
                "vendor": vendor,
                "db_names": db_names,
                "target_width_mm": target_width_mm,
                "color_mode": color_mode,
                "modeling_mode": modeling_mode,
                "spacer_thick": spacer_thick,
                "structure_mode": structure_mode,
                "printer_id": printer_id,
                "slicer": slicer,
                "nozzle_size": nozzle_size,
            },
            extra,
        )
        with _client() as client:
            result = client.convert_batch(
                image_paths,
                fields,
                project_lut=project_lut_path,
                project_materials=project_materials_path,
            )
            return maybe_download(client, result, save_path, ("download_url",))

    return _call(_run)


@mcp.tool()
def lumina_replace_color(
    session_id: str,
    selected_color: str,
    replacement_color: str,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """在预览会话中替换单个颜色（POST /api/convert/replace-color）。

    字段与官方 ColorReplaceRequest 一致：session_id、selected_color、replacement_color（hex），
    以及可选 operation_id。必须先完成 preview。
    """

    def _run() -> Any:
        payload: dict[str, Any] = {
            "session_id": session_id,
            "selected_color": selected_color,
            "replacement_color": replacement_color,
        }
        if operation_id:
            payload["operation_id"] = operation_id
        with _client() as client:
            return client.replace_color(payload)

    return _call(_run)


@mcp.tool()
def lumina_replace_colors_batch(
    session_id: str,
    replacements: list[dict[str, str]],
    operation_id: str | None = None,
) -> dict[str, Any]:
    """一次请求批量替换多个颜色（POST /api/convert/replace-colors-batch）。

    replacements 为官方 ColorReplacePair 列表，每项含 selected_color、replacement_color。
    """

    def _run() -> Any:
        payload: dict[str, Any] = {
            "session_id": session_id,
            "replacements": replacements,
        }
        if operation_id:
            payload["operation_id"] = operation_id
        with _client() as client:
            return client.replace_colors_batch(payload)

    return _call(_run)


@mcp.tool()
def lumina_merge_colors(
    session_id: str,
    merge_enable: bool = True,
    merge_threshold: float = 0.5,
    merge_max_distance: int = 20,
) -> dict[str, Any]:
    """预览合并相近颜色的效果（POST /api/convert/merge-colors）。

    字段与官方 ColorMergePreviewRequest 一致。必须先完成 preview。
    """

    def _run() -> Any:
        with _client() as client:
            return client.merge_colors(
                {
                    "session_id": session_id,
                    "merge_enable": merge_enable,
                    "merge_threshold": merge_threshold,
                    "merge_max_distance": merge_max_distance,
                }
            )

    return _call(_run)


@mcp.tool()
def lumina_download_file(url_or_path: str, save_path: str) -> dict[str, Any]:
    """下载官方响应中的文件地址到本地，通常是 /api/files/{file_id}（GET）。

    url_or_path 可为相对路径或完整 URL；save_path 为本机文件或目录。
    """

    def _run() -> Any:
        with _client() as client:
            return client.download(url_or_path, save_path)

    return _call(_run)


# ---------------------------------------------------------------------------
# Calibration / extractor
# ---------------------------------------------------------------------------


@mcp.tool()
def lumina_calibration_generate(
    color_mode: str = "4-Color (RYBW)",
    block_size: float = 5.0,
    gap: float = 0.84,
    backing_thickness: float = 1.2,
    eight_color_full_export: bool = False,
    printer_id: str = "bambu-h2d",
    slicer: str = "BambuStudio",
    nozzle_size: str = "0.4",
    custom_3mf_template_id: str | None = None,
    device_profile_id: str | None = None,
    build_plate_id: str | None = None,
    save_path: str | None = None,
) -> dict[str, Any]:
    """生成可打印校准板（POST /api/calibration/generate）。字段与官方 CalibrationGenerateRequest 一致。

    color_mode 使用校准专用官方取值，例如 5-Color Extended (1444)。
    可选 save_path 下载 download_url。
    """

    def _run() -> Any:
        payload = _merge_params(
            {
                "color_mode": color_mode,
                "block_size": block_size,
                "gap": gap,
                "backing_thickness": backing_thickness,
                "eight_color_full_export": eight_color_full_export,
                "printer_id": printer_id,
                "slicer": slicer,
                "nozzle_size": nozzle_size,
                "custom_3mf_template_id": custom_3mf_template_id,
                "device_profile_id": device_profile_id,
                "build_plate_id": build_plate_id,
            }
        )
        with _client() as client:
            result = client.calibration_generate(payload)
            return maybe_download(client, result, save_path, ("download_url",))

    return _call(_run)


@mcp.tool()
def lumina_extractor_extract(
    corner_points: list[list[int]],
    image_path: str | None = None,
    color_mode: str = "4-Color (RYBW)",
    page: str = "Page 1",
    eight_color_full_export: bool = False,
    offset_x: int = 0,
    offset_y: int = 0,
    zoom: float = 1.0,
    distortion: float = 0.0,
    vignette_correction: bool = False,
    auto_wb: bool = False,
    colorchecker_calibrated_file_id: str | None = None,
    corner_points_width: float | None = None,
    corner_points_height: float | None = None,
    workspace_session_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """从校准板照片提取颜色（POST /api/extractor/extract，multipart）。

    corner_points：4 个角点 [[x,y],...] ，将按官方要求作为 JSON 表单字段发送。
    image_path：本机照片路径。若改用 colorchecker_calibrated_file_id 则可不传图像。
    其余字段名与官方表单一致。
    """

    def _run() -> Any:
        import json as _json

        fields = _merge_params(
            {
                "corner_points": _json.dumps(corner_points, ensure_ascii=False),
                "color_mode": color_mode,
                "page": page,
                "eight_color_full_export": eight_color_full_export,
                "offset_x": offset_x,
                "offset_y": offset_y,
                "zoom": zoom,
                "distortion": distortion,
                "vignette_correction": vignette_correction,
                "auto_wb": auto_wb,
                "colorchecker_calibrated_file_id": colorchecker_calibrated_file_id,
                "corner_points_width": corner_points_width,
                "corner_points_height": corner_points_height,
                "workspace_session_id": workspace_session_id,
            },
            extra,
        )
        with _client() as client:
            return client.extractor_extract(fields, image_path=image_path)

    return _call(_run)


@mcp.tool()
def lumina_extractor_manual_fix(
    override_color: str,
    session_id: str = "",
    lut_path: str = "",
    cell_coord: list[int] | None = None,
    row_index: int | None = None,
) -> dict[str, Any]:
    """手工修正提取结果中的单个 LUT 单元格（POST /api/extractor/manual-fix）。

    字段与官方 ExtractorManualFixRequest 一致：必须提供 override_color（hex），
    以及 row_index 或 cell_coord（[row, col]）。优先用 session_id 定位 LUT，lut_path 可选。
    """

    def _run() -> Any:
        payload: dict[str, Any] = {
            "override_color": override_color,
            "session_id": session_id,
            "lut_path": lut_path,
        }
        if cell_coord is not None:
            payload["cell_coord"] = cell_coord
        if row_index is not None:
            payload["row_index"] = row_index
        with _client() as client:
            return client.extractor_manual_fix(payload)

    return _call(_run)


@mcp.tool()
def lumina_extractor_confirm_palette(
    session_id: str,
    palette: list[dict[str, Any]],
    manufacturer: str = "",
    type: str = "",
) -> dict[str, Any]:
    """确认提取后的调色板（POST /api/extractor/confirm-palette）。

    字段与官方 ConfirmPaletteRequest 一致。palette 每项含 color、material、
    可选 hex_color、color_name。确认后再用 lumina_extractor_install_lut 写入本地库。
    """

    def _run() -> Any:
        with _client() as client:
            return client.extractor_confirm_palette(
                {
                    "session_id": session_id,
                    "palette": palette,
                    "manufacturer": manufacturer,
                    "type": type,
                }
            )

    return _call(_run)


@mcp.tool()
def lumina_extractor_install_lut(session_id: str) -> dict[str, Any]:
    """把已确认的提取 LUT 安装到本地库（POST /api/extractor/{session_id}/install-lut）。

    必须先 extract 再 confirm-palette。
    """

    def _run() -> Any:
        with _client() as client:
            return client.extractor_install_lut(session_id)

    return _call(_run)


def main() -> None:
    log.info(
        "Starting lumina-studio MCP v%s (stdio); API %s; routes verified against %s",
        __version__,
        resolve_base_url(),
        LUMINA_API_REF,
    )
    mcp.run()


if __name__ == "__main__":
    main()
