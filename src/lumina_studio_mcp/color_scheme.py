"""Suggest a practical Lumina multi-color FDM filament scheme from one image.

The suggestion is computed locally. Lumina Studio has no photo-to-scheme
endpoint; the calibration extractor only reads calibration-board photos.
When the local API is up, the scheme is matched to LUTs and saved materials
through endpoints that already exist:

- GET /api/lut/list
- GET /api/lut/catalog
- GET /api/lut/{lut_name}/info
- GET /api/extractor/gradient-card-materials

Slot reference RGB values are the official ``ColorSystem`` preview swatches
from Lumina-Layers ``config.py`` at the revision in ``LUMINA_API_REF``.
They only help pick a mode and explain the mapping. They are not measured
filament colors and they are not a copy of the mixing pipeline.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from lumina_studio_mcp.client import LuminaAPIError, _require_file
from lumina_studio_mcp.constants import COLOR_MODES

_MAX_EDGE = 96
_MERGE_DISTANCE = 36.0
_DETAIL_LUT_LIMIT = 3
_NATIVE_LIMIT = 6
_MATERIAL_MATCH_DISTANCE = 100.0
_SLOT_COST = 0.03
_COVERAGE_SCALE = 140.0

_RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}


@dataclass(frozen=True)
class Slot:
    name: str
    name_zh: str
    rgb: tuple[int, int, int]
    kind: str  # white | black | chromatic


@dataclass(frozen=True)
class ModeSpec:
    color_mode: str
    slots: tuple[Slot, ...]
    blurb: str


def _slot(name: str, name_zh: str, rgb: tuple[int, int, int], kind: str) -> Slot:
    return Slot(name=name, name_zh=name_zh, rgb=rgb, kind=kind)


# Preview swatches from config.ColorSystem at the pinned Lumina-Layers revision.
_WHITE = _slot("White", "白", (255, 255, 255), "white")
_BLACK = _slot("Black", "黑", (0, 0, 0), "black")
_CYAN = _slot("Cyan", "青", (0, 134, 214), "chromatic")
_MAGENTA = _slot("Magenta", "品红", (236, 0, 140), "chromatic")
_YELLOW = _slot("Yellow", "黄", (244, 238, 42), "chromatic")
_RED = _slot("Red", "红", (220, 20, 60), "chromatic")
_BLUE = _slot("Blue", "蓝", (0, 100, 240), "chromatic")
_GREEN = _slot("Green", "绿", (0, 174, 66), "chromatic")
_DEEP_BLUE = _slot("Deep Blue", "深蓝", (10, 41, 137), "chromatic")
_RED_8 = _slot("Red", "红", (193, 46, 31), "chromatic")

MODES: tuple[ModeSpec, ...] = (
    ModeSpec(
        "BW (Black & White)",
        (_WHITE, _BLACK),
        "黑白两色，适合灰阶图",
    ),
    ModeSpec(
        "4-Color (CMYW)",
        (_WHITE, _CYAN, _MAGENTA, _YELLOW),
        "白、青、品红、黄",
    ),
    ModeSpec(
        "4-Color (RYBW)",
        (_WHITE, _RED, _YELLOW, _BLUE),
        "白、红、黄、蓝",
    ),
    ModeSpec(
        "5-Color Extended",
        (_WHITE, _RED, _YELLOW, _BLUE, _BLACK),
        "白、红、黄、蓝、黑",
    ),
    ModeSpec(
        "6-Color (CMYWGK 1296)",
        (_WHITE, _CYAN, _MAGENTA, _GREEN, _YELLOW, _BLACK),
        "白、青、品红、绿、黄、黑",
    ),
    ModeSpec(
        "6-Color (RYBWGK 1296)",
        (_WHITE, _RED, _YELLOW, _BLUE, _GREEN, _BLACK),
        "白、红、黄、蓝、绿、黑",
    ),
    ModeSpec(
        "8-Color Max",
        (_WHITE, _CYAN, _MAGENTA, _YELLOW, _BLACK, _RED_8, _DEEP_BLUE, _GREEN),
        "白、青、品红、黄、黑、红、深蓝、绿",
    ),
)

_MODE_BY_NAME = {mode.color_mode: mode for mode in MODES}

_NAME_ANCHORS: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("红", (220, 20, 60)),
    ("品红", (236, 0, 140)),
    ("粉", (255, 170, 190)),
    ("橙", (230, 120, 20)),
    ("黄", (244, 220, 40)),
    ("绿", (0, 174, 66)),
    ("青", (0, 134, 214)),
    ("蓝", (0, 100, 240)),
    ("深蓝", (10, 41, 137)),
    ("紫", (120, 40, 180)),
    ("棕", (120, 72, 36)),
)


@dataclass
class _Cluster:
    count: int
    sr: float
    sg: float
    sb: float
    sx: float
    sy: float

    def rgb(self) -> tuple[int, int, int]:
        return (
            _clamp_channel(self.sr / self.count),
            _clamp_channel(self.sg / self.count),
            _clamp_channel(self.sb / self.count),
        )

    def center(self) -> tuple[float, float]:
        return (self.sx / self.count, self.sy / self.count)

    def share(self, total: int) -> float:
        return self.count / total if total else 0.0

    def merged(self, other: _Cluster) -> _Cluster:
        return _Cluster(
            count=self.count + other.count,
            sr=self.sr + other.sr,
            sg=self.sg + other.sg,
            sb=self.sb + other.sb,
            sx=self.sx + other.sx,
            sy=self.sy + other.sy,
        )


def build_color_scheme(
    image_path: str,
    *,
    max_colors: int = 6,
    color_mode: str | None = None,
) -> dict[str, Any]:
    """Return a filament scheme for one local image. Does not call the API."""

    if isinstance(max_colors, bool) or not isinstance(max_colors, int) or not 1 <= max_colors <= 8:
        raise LuminaAPIError("max_colors 必须是 1 到 8 的整数。")

    requested = _resolve_requested_mode(color_mode)
    path = _require_file(image_path)
    suffix = path.suffix.lower()
    if suffix == ".svg" or suffix not in _RASTER_SUFFIXES:
        raise LuminaAPIError(
            "拼色方案需要光栅图像（png、jpeg、webp、gif、bmp、tiff）。"
            f"当前文件是 {suffix or '无扩展名'}：{path}"
        )

    samples, size = _load_samples(path)
    if not samples:
        raise LuminaAPIError(f"图像没有可用的不透明像素：{path}")

    clusters = _cluster_samples(samples)
    if not clusters:
        raise LuminaAPIError(f"无法从图像中归纳颜色：{path}")

    ranked = _rank_modes(clusters, len(samples))
    if requested is None:
        chosen = ranked[0][0]
        source = "auto"
    else:
        chosen = _mode_for_request(requested)
        source = "user"

    total = len(samples)
    displayed = _present_colors(clusters, total, max_colors)
    slots = _present_slots(chosen, clusters, total)
    essential = sum(1 for slot in slots if slot["essential"])
    represented = round(sum(item["share"] for item in displayed), 4)
    notes = [
        "Lumina 用少数耗材叠层混出更多颜色。colors 是画面里看到的颜色，真正要准备的是 color_mode 对应的整组槽位。",
        "槽位 reference_hex 是官方 ColorSystem 预览色，用来说明该槽大致是什么颜色，不是本机实测耗材。",
        "本结果没有调用预览或生成。校准板提取（lumina_extractor_extract）只适用于校准板照片。",
    ]
    if source == "user":
        auto_mode = ranked[0][0].color_mode
        if auto_mode != chosen.color_mode:
            notes.append(f"已按指定的 color_mode 映射。若不指定，自动判断会更接近 {auto_mode}。")
    if chosen.color_mode == "Merged":
        notes.append("Merged 是合并 LUT 的官方模式，材料槽按 8-Color Max 理解。自动推荐不会选择 Merged。")

    poor = _poorly_covered(chosen, clusters, total)
    if poor:
        names = "、".join(item["name"] for item in poor[:3])
        notes.append(f"这些画面色离最近槽位较远，叠色只能近似：{names}。建议预览后再决定要不要换模式。")

    summary = _summary(chosen, displayed, essential)
    alternatives = [
        _alternative(mode, penalty, clusters, total)
        for mode, penalty in ranked
        if mode.color_mode != chosen.color_mode
    ][:2]
    chosen_penalty = _mode_penalty(chosen, clusters, total)

    return {
        "image_path": str(path),
        "summary": summary,
        "recommended_color_count": len(chosen.slots),
        "essential_color_count": essential,
        "color_mode": chosen.color_mode,
        "color_mode_source": source,
        "color_mode_blurb": chosen.blurb,
        "fit": _fit_value(chosen_penalty),
        "colors": displayed,
        "represented_share": represented,
        "slot_mapping": slots,
        "alternatives": alternatives,
        "notes": notes,
        "analysis": {
            "image_size": [size[0], size[1]],
            "sampled_pixels": total,
        },
    }


def attach_api_mapping(client: Any, scheme: Mapping[str, Any]) -> dict[str, Any]:
    """Match a local scheme to LUTs and saved materials. Never calls preview."""

    mode_name = str(scheme.get("color_mode") or "")
    slots = scheme.get("slot_mapping") if isinstance(scheme.get("slot_mapping"), list) else []
    base: dict[str, Any] = {
        "reachable": False,
        "base_url": getattr(client, "base_url", None),
        "preview_generated": False,
        "generate_succeeded": False,
        "endpoints_called": [],
        "matched_luts": [],
        "matched_lut_count": 0,
        "native_sources": [],
        "slot_materials": [],
        "material_count": 0,
    }

    try:
        listed = client.list_luts()
    except LuminaAPIError as exc:
        if _is_unreachable(exc):
            base["error"] = str(exc)
            base["message"] = "Lumina API 未连通。上面的拼色方案只来自图像，没有 LUT 或耗材对照，也没有预览或生成。"
            return base
        base["reachable"] = True
        base["error"] = str(exc)
        base["message"] = "已连上 Lumina API，但列出 LUT 失败。拼色方案仍然有效，没有假装预览成功。"
        return base

    base["reachable"] = True
    base["endpoints_called"].append("GET /api/lut/list")
    matches = _matching_luts(listed, mode_name)
    base["matched_lut_count"] = len(matches)
    warnings: list[str] = []
    detailed: list[dict[str, Any]] = []
    detail_targets = [
        item
        for item in matches[:_DETAIL_LUT_LIMIT]
        if isinstance(item.get("name"), str) and item.get("name")
    ]
    if detail_targets:
        base["endpoints_called"].append("GET /api/lut/{lut_name}/info")
    for item in detail_targets:
        name = str(item["name"])
        try:
            info = client.lut_info(name)
        except LuminaAPIError as exc:
            warnings.append(f"读取 LUT {name} 的信息失败：{exc}")
            detailed.append({**item, "palette": [], "preview_hint": _legacy_hint(name, mode_name)})
            continue
        if not isinstance(info, Mapping):
            warnings.append(f"LUT {name} 的信息不是预期的对象。")
            detailed.append({**item, "palette": [], "preview_hint": _legacy_hint(name, mode_name)})
            continue
        detailed.append(
            {
                **item,
                "color_count": info.get("color_count"),
                "palette": _palette_from_info(info, slots),
                "preview_hint": _legacy_hint(name, mode_name),
            }
        )
    base["matched_luts"] = detailed
    if not matches:
        warnings.append(f"本机 LUT 列表里没有 color_mode 为 {mode_name} 的预设。")

    try:
        catalog = client.lut_catalog()
    except LuminaAPIError as exc:
        warnings.append(f"读取 LUT 目录失败：{exc}")
        catalog = None
    else:
        base["endpoints_called"].append("GET /api/lut/catalog")
        base["native_sources"] = _matching_native_sources(catalog, mode_name)

    try:
        library = client.list_gradient_card_materials()
    except LuminaAPIError as exc:
        warnings.append(f"读取已保存耗材失败：{exc}")
        library = None
    else:
        base["endpoints_called"].append("GET /api/extractor/gradient-card-materials")
        materials = _material_items(library)
        base["material_count"] = len(materials)
        base["slot_materials"] = _match_materials(materials, slots)
        hint = _material_archive_hint(base["slot_materials"], slots, mode_name)
        if hint:
            base["material_archive_hint"] = hint

    if warnings:
        base["warnings"] = warnings
    if base["matched_luts"] or base["native_sources"] or base["slot_materials"]:
        base["message"] = (
            "已对照本机 LUT 和已保存耗材。这是按颜色距离做的对应，不是 Lumina 预览，也没有生成 3MF。"
        )
    else:
        base["message"] = "已连上 Lumina API，但没有找到能对上这个 color_mode 的 LUT 或带颜色的已保存耗材。没有执行预览或生成。"
    return base


def canonical_color_mode(value: str | None) -> str | None:
    """Map a public or legacy color-mode label onto ``COLOR_MODES`` when possible."""

    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    for official in COLOR_MODES:
        if text == official:
            return official
    key = "".join(ch for ch in text.lower() if ch.isalnum())
    if "5color" in key and "extended" in key:
        return "5-Color Extended"
    if key == "rybwgk" or ("6color" in key and "rybw" in key):
        return "6-Color (RYBWGK 1296)"
    if key == "cmywgk" or "6color" in key:
        return "6-Color (CMYWGK 1296)"
    if key == "cmyw" or ("4color" in key and "cmyw" in key):
        return "4-Color (CMYW)"
    if key in {"rybw", "4color"} or "4color" in key:
        return "4-Color (RYBW)"
    if "8color" in key:
        return "8-Color Max"
    if key in {"bw", "bwblackwhite"}:
        return "BW (Black & White)"
    if key == "merged":
        return "Merged"
    return None


def _resolve_requested_mode(color_mode: str | None) -> str | None:
    if color_mode is None:
        return None
    if not isinstance(color_mode, str) or not color_mode.strip():
        return None
    canonical = canonical_color_mode(color_mode)
    if canonical is None:
        official = "、".join(COLOR_MODES)
        raise LuminaAPIError(f"color_mode 不是官方取值。可用：{official}。")
    return canonical


def _mode_for_request(color_mode: str) -> ModeSpec:
    found = _MODE_BY_NAME.get(color_mode)
    if found is not None:
        return found
    eight = _MODE_BY_NAME["8-Color Max"]
    return ModeSpec(color_mode, eight.slots, "合并 LUT，槽位按 8 色理解")


def _load_samples(path: Any) -> tuple[list[tuple[int, int, int, float, float]], tuple[int, int]]:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise LuminaAPIError("读取图像需要 Pillow。请重新安装本包依赖。") from exc

    try:
        with Image.open(path) as image:
            image = image.convert("RGBA")
            width, height = image.size
            if max(width, height) > _MAX_EDGE:
                image.thumbnail((_MAX_EDGE, _MAX_EDGE))
            resized = image.size
            # Pillow 13 deprecates getdata(); older Pillow only has getdata().
            reader = getattr(image, "get_flattened_data", None)
            pixels = list(reader() if reader is not None else image.getdata())
    except UnidentifiedImageError as exc:
        raise LuminaAPIError(f"无法把该文件当作图像读取：{path}") from exc
    except OSError as exc:
        raise LuminaAPIError(f"读取图像失败：{path}（{exc}）") from exc

    sample_w, sample_h = resized
    samples: list[tuple[int, int, int, float, float]] = []
    for index, pixel in enumerate(pixels):
        red, green, blue, alpha = pixel
        if alpha < 16:
            continue
        x = index % sample_w
        y = index // sample_w
        nx = (x + 0.5) / sample_w
        ny = (y + 0.5) / sample_h
        samples.append((red, green, blue, nx, ny))
    return samples, (width, height)


def _cluster_samples(samples: Sequence[tuple[int, int, int, float, float]]) -> list[_Cluster]:
    bins: dict[tuple[Any, ...], _Cluster] = {}
    for red, green, blue, nx, ny in samples:
        key = _bin_key(red, green, blue)
        current = bins.get(key)
        if current is None:
            bins[key] = _Cluster(1, float(red), float(green), float(blue), nx, ny)
        else:
            current.count += 1
            current.sr += red
            current.sg += green
            current.sb += blue
            current.sx += nx
            current.sy += ny

    total = len(samples)
    kept = [item for item in bins.values() if _keep_cluster(item, total)]
    if not kept:
        kept = [max(bins.values(), key=lambda item: item.count)]
    merged = _merge_clusters(kept)
    merged.sort(key=lambda item: item.count, reverse=True)
    return merged[:12]


def _bin_key(red: int, green: int, blue: int) -> tuple[Any, ...]:
    hue, sat, val = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    if val < 0.14:
        return ("black",)
    if sat < 0.12 and val > 0.86:
        return ("white",)
    if sat < 0.12:
        return ("gray", int(val * 4))
    band = 0 if val < 0.4 else 1 if val < 0.75 else 2
    return ("hue", int(hue * 24) % 24, band)


def _keep_cluster(cluster: _Cluster, total: int) -> bool:
    share = cluster.share(total)
    _hue, sat, _val = _hsv(cluster.rgb())
    if sat >= 0.45 and share >= 0.02:
        return True
    return share >= 0.04


def _merge_clusters(clusters: list[_Cluster]) -> list[_Cluster]:
    items = list(clusters)
    while len(items) > 1:
        best_i = 0
        best_j = 1
        best_dist = _rgb_distance(items[0].rgb(), items[1].rgb())
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                dist = _rgb_distance(items[i].rgb(), items[j].rgb())
                if dist < best_dist:
                    best_dist = dist
                    best_i, best_j = i, j
        if best_dist > _MERGE_DISTANCE:
            break
        merged = items[best_i].merged(items[best_j])
        next_items = [item for index, item in enumerate(items) if index not in {best_i, best_j}]
        next_items.append(merged)
        items = next_items
    return items


def _rank_modes(
    clusters: Sequence[_Cluster],
    total: int,
) -> list[tuple[ModeSpec, float]]:
    scored = [(mode, _mode_penalty(mode, clusters, total)) for mode in MODES]
    scored.sort(key=lambda item: (item[1], len(item[0].slots), item[0].color_mode))
    return scored


def _mode_penalty(mode: ModeSpec, clusters: Sequence[_Cluster], total: int) -> float:
    penalty = _SLOT_COST * max(0, len(mode.slots) - 2)
    for cluster in clusters:
        dist = _coverage_distance(mode, cluster.rgb())
        penalty += cluster.share(total) * min(dist / _COVERAGE_SCALE, 1.25)
    return penalty


def _present_colors(clusters: Sequence[_Cluster], total: int, max_colors: int) -> list[dict[str, Any]]:
    ordered = sorted(clusters, key=lambda item: item.count, reverse=True)[:max_colors]
    presented: list[dict[str, Any]] = []
    for rank, cluster in enumerate(ordered):
        rgb = cluster.rgb()
        share = round(cluster.share(total), 4)
        role = _color_role(rgb, share, rank)
        nx, ny = cluster.center()
        presented.append(
            {
                "hex": _hex(rgb),
                "name": _color_name(rgb),
                "share": share,
                "role": role,
                "region": _region_note(nx, ny, role),
            }
        )
    return presented


def _present_slots(
    mode: ModeSpec,
    clusters: Sequence[_Cluster],
    total: int,
) -> list[dict[str, Any]]:
    owners: list[tuple[Slot, list[dict[str, Any]], float]] = [(slot, [], 0.0) for slot in mode.slots]
    for cluster in clusters:
        rgb = cluster.rgb()
        slot_index = _nearest_slot_index(mode, rgb)
        slot, matched, _share = owners[slot_index]
        share = cluster.share(total)
        owners[slot_index] = (slot, matched, owners[slot_index][2] + share)
        matched.append({"hex": _hex(rgb), "name": _color_name(rgb), "share": round(share, 4)})

    rows: list[dict[str, Any]] = []
    for index, (slot, matched, share) in enumerate(owners):
        matched.sort(key=lambda item: item["share"], reverse=True)
        emphasis, essential = _slot_emphasis(mode, slot, share)
        rows.append(
            {
                "slot": slot.name,
                "slot_zh": slot.name_zh,
                "slot_index": index,
                "reference_hex": _hex(slot.rgb),
                "emphasis": emphasis,
                "essential": essential,
                "share": round(share, 4),
                "matched_colors": matched[:5],
                "usage": _slot_usage(slot, emphasis),
            }
        )
    return rows


def _slot_emphasis(mode: ModeSpec, slot: Slot, share: float) -> tuple[str, bool]:
    if mode.color_mode == "BW (Black & White)":
        if share >= 0.25:
            return "dominant", True
        if slot.kind == "white":
            return "base", True
        return "accent", True
    if slot.kind == "white":
        if share >= 0.35:
            return "dominant", True
        return "base", True
    if share >= 0.18:
        return "dominant", True
    if share >= 0.05:
        return "accent", True
    if slot.kind == "black" and share >= 0.04:
        return "accent", True
    return "support", False


def _slot_usage(slot: Slot, emphasis: str) -> str:
    if emphasis == "base":
        return f"{slot.name_zh}作为底材，Lumina 叠色通常保留这一槽。"
    if emphasis == "dominant":
        return f"画面主色落在{slot.name_zh}槽。"
    if emphasis == "accent":
        return f"画面里的点缀或暗部落在{slot.name_zh}槽。"
    return f"{slot.name_zh}槽在这张图里占比低。该模式的 LUT 仍会引用它，打印时建议装齐。"


def _color_role(rgb: tuple[int, int, int], share: float, rank: int) -> str:
    _hue, sat, val = _hsv(rgb)
    if val < 0.18:
        return "shadow"
    if sat < 0.14 and val >= 0.82:
        return "highlight"
    if share >= 0.22 or (rank == 0 and share >= 0.15 and sat >= 0.14):
        return "dominant"
    if share < 0.08 and sat >= 0.35:
        return "accent"
    return "secondary"


def _region_note(nx: float, ny: float, role: str) -> str:
    horizontal = "左侧" if nx < 0.38 else "右侧" if nx > 0.62 else "中部"
    vertical = "上方" if ny < 0.38 else "下方" if ny > 0.62 else "中部"
    if horizontal == "中部" and vertical == "中部":
        place = "画面中部"
    elif horizontal == "中部":
        place = f"画面{vertical}"
    elif vertical == "中部":
        place = f"画面{horizontal}"
    else:
        place = f"画面{vertical}{horizontal}"
    if role == "dominant":
        return f"大面积主色，集中在{place}"
    if role == "accent":
        return f"小面积点缀，集中在{place}"
    if role == "shadow":
        return f"暗部，集中在{place}"
    if role == "highlight":
        return f"亮部，集中在{place}"
    return f"次要色块，集中在{place}"


def _color_name(rgb: tuple[int, int, int]) -> str:
    _hue, sat, val = _hsv(rgb)
    if sat < 0.14:
        if val >= 0.88:
            return "白"
        if val <= 0.16:
            return "黑"
        if val >= 0.62:
            return "浅灰"
        if val <= 0.32:
            return "深灰"
        return "灰"
    name, anchor = min(_NAME_ANCHORS, key=lambda item: _rgb_distance(rgb, item[1]))
    dist = _rgb_distance(rgb, anchor)
    if val < 0.35:
        return f"深{name}"
    if val > 0.9 and sat < 0.45:
        return f"浅{name}"
    if dist > 75:
        return f"近{name}"
    return name


def _summary(mode: ModeSpec, colors: Sequence[Mapping[str, Any]], essential: int) -> str:
    dominant = [item for item in colors if item.get("role") == "dominant"]
    accents = [item for item in colors if item.get("role") == "accent"]
    pieces = [f"建议用 {mode.color_mode}，按该模式装 {len(mode.slots)} 色（{mode.blurb}）"]
    if dominant:
        pieces.append("主色 " + "、".join(f"{item['name']} {item['hex']}" for item in dominant))
    if accents:
        pieces.append("点缀 " + "、".join(f"{item['name']} {item['hex']}" for item in accents))
    if essential < len(mode.slots):
        pieces.append(f"这张图主要用到 {essential} 个槽，其余用量少，但打印时仍建议按模式装齐")
    else:
        pieces.append("这些槽都会用到")
    return "。".join(pieces) + "。"


def _alternative(
    mode: ModeSpec,
    penalty: float,
    clusters: Sequence[_Cluster],
    total: int,
) -> dict[str, Any]:
    weak = _poorly_covered(mode, clusters, total)
    if weak:
        reason = "这些颜色覆盖较弱：" + "、".join(item["name"] for item in weak[:3])
    elif len(mode.slots) < 5:
        reason = "颜色覆盖接近，材料更少。"
    else:
        reason = "颜色覆盖接近，材料更多。"
    return {
        "color_mode": mode.color_mode,
        "fit": _fit_value(penalty),
        "reason": reason,
    }


def _fit_value(penalty: float) -> float:
    return round(max(0.0, 1.0 - min(penalty, 1.5) / 1.5), 3)


def _poorly_covered(
    mode: ModeSpec,
    clusters: Sequence[_Cluster],
    total: int,
) -> list[dict[str, Any]]:
    weak: list[dict[str, Any]] = []
    for cluster in clusters:
        if cluster.share(total) < 0.05:
            continue
        rgb = cluster.rgb()
        dist = _coverage_distance(mode, rgb)
        if dist >= 90:
            weak.append({"name": _color_name(rgb), "hex": _hex(rgb), "distance": round(dist, 1)})
    return weak


def _matching_luts(payload: Any, color_mode: str) -> list[dict[str, Any]]:
    rows = _extract_list(payload, "luts")
    matched: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        raw_mode = row.get("color_mode")
        if canonical_color_mode(raw_mode if isinstance(raw_mode, str) else None) != color_mode:
            continue
        name = row.get("name")
        if not isinstance(name, str):
            continue
        matched.append(
            {
                "name": name,
                "color_mode": color_mode,
                "source_kind": "legacy_single",
                "lut_name": name,
            }
        )
    return matched


def _matching_native_sources(payload: Any, color_mode: str) -> list[dict[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    groups = payload.get("native_brand_groups")
    if not isinstance(groups, list):
        return []
    found: list[dict[str, Any]] = []
    for group in groups:
        if not isinstance(group, Mapping):
            continue
        options = group.get("db_options")
        if not isinstance(options, list):
            continue
        names: list[str] = []
        for option in options:
            if not isinstance(option, Mapping):
                continue
            raw_mode = option.get("color_mode")
            if canonical_color_mode(raw_mode if isinstance(raw_mode, str) else None) != color_mode:
                continue
            name = option.get("name")
            if isinstance(name, str) and name:
                names.append(name)
        if not names:
            continue
        defaults = group.get("default_db_names")
        chosen = [
            name
            for name in defaults
            if isinstance(name, str) and name in names
        ] if isinstance(defaults, list) else []
        db_names = chosen or names
        found.append(
            {
                "source_kind": "native_bundle",
                "material_type": group.get("material_type"),
                "vendor": group.get("vendor"),
                "display_name": group.get("display_name"),
                "db_names": db_names,
                "color_mode": color_mode,
                "preview_hint": {
                    "source_kind": "native_bundle",
                    "material_type": group.get("material_type"),
                    "vendor": group.get("vendor"),
                    "db_names": db_names,
                    "color_mode": color_mode,
                    "note": "这些字段可传给 lumina_convert_preview。本工具没有执行预览。",
                },
            }
        )
        if len(found) >= _NATIVE_LIMIT:
            break
    return found


def _palette_from_info(info: Any, slots: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(info, Mapping):
        return []
    palette = info.get("palette")
    if not isinstance(palette, list):
        return []
    rows: list[dict[str, Any]] = []
    for entry in palette:
        if not isinstance(entry, Mapping):
            continue
        hex_color = _normalize_hex(entry.get("hex_color"))
        rgb = _parse_hex(hex_color) if hex_color else None
        slot_name = _slot_name_for_palette(entry, rgb, slots)
        rows.append(
            {
                "color": entry.get("color"),
                "material": entry.get("material"),
                "hex_color": hex_color,
                "color_name": entry.get("color_name"),
                "maps_to_slot": slot_name,
            }
        )
    return rows


def _slot_name_for_palette(
    entry: Mapping[str, Any],
    rgb: tuple[int, int, int] | None,
    slots: Sequence[Mapping[str, Any]],
) -> str | None:
    if rgb is not None and slots:
        best_name = None
        best_dist = 10**9
        for slot in slots:
            ref = _parse_hex(slot.get("reference_hex") if isinstance(slot.get("reference_hex"), str) else None)
            name = slot.get("slot")
            if ref is None or not isinstance(name, str):
                continue
            dist = _rgb_distance(rgb, ref)
            if dist < best_dist:
                best_dist = dist
                best_name = name
        if best_name is not None:
            return best_name
    label = " ".join(
        str(entry.get(key) or "")
        for key in ("color", "color_name", "material")
    )
    return _slot_name_from_label(label, slots)


def _slot_name_from_label(label: str, slots: Sequence[Mapping[str, Any]]) -> str | None:
    folded = label.lower()
    for slot in slots:
        name = slot.get("slot")
        zh = slot.get("slot_zh")
        if isinstance(name, str) and name.lower() in folded:
            return name
        if isinstance(zh, str) and zh and zh in label:
            return name if isinstance(name, str) else None
    return None


def _material_items(payload: Any) -> list[Mapping[str, Any]]:
    return [item for item in _extract_list(payload, "materials") if isinstance(item, Mapping)]


def _match_materials(
    materials: Sequence[Mapping[str, Any]],
    slots: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    colored: list[tuple[Mapping[str, Any], tuple[int, int, int]]] = []
    for item in materials:
        rgb = _material_rgb(item)
        if rgb is not None:
            colored.append((item, rgb))
    matched: list[dict[str, Any]] = []
    used: set[int] = set()
    for slot in slots:
        ref = _parse_hex(slot.get("reference_hex") if isinstance(slot.get("reference_hex"), str) else None)
        name = slot.get("slot")
        if ref is None or not isinstance(name, str):
            continue
        best_index = None
        best_dist = 10**9
        for index, (_item, rgb) in enumerate(colored):
            if index in used:
                continue
            dist = _rgb_distance(rgb, ref)
            if dist < best_dist:
                best_dist = dist
                best_index = index
        if best_index is None or best_dist > _MATERIAL_MATCH_DISTANCE:
            continue
        used.add(best_index)
        item, rgb = colored[best_index]
        matched.append(
            {
                "slot": name,
                "directory_name": item.get("directory_name"),
                "material_name": item.get("material_name"),
                "brand": item.get("brand"),
                "material_type": item.get("material_type"),
                "hex": _hex(rgb),
                "distance": round(best_dist, 1),
            }
        )
    return matched


def _material_archive_hint(
    matched: Sequence[Mapping[str, Any]],
    slots: Sequence[Mapping[str, Any]],
    color_mode: str,
) -> dict[str, Any] | None:
    by_slot = {item.get("slot"): item for item in matched}
    names: list[str] = []
    for slot in slots:
        item = by_slot.get(slot.get("slot"))
        directory_name = item.get("directory_name") if isinstance(item, Mapping) else None
        if not isinstance(directory_name, str) or not directory_name:
            return None
        names.append(directory_name)
    if len(names) != len(slots):
        return None
    return {
        "material_source": "material_archive",
        "selected_materials": names,
        "color_mode": color_mode,
        "note": "每个槽都有较接近的已保存耗材。这些字段可传给 lumina_convert_preview。本工具没有执行预览。",
    }


def _material_rgb(item: Mapping[str, Any]) -> tuple[int, int, int] | None:
    display = item.get("display")
    if isinstance(display, Mapping):
        palette = display.get("palette_rgb")
        rgb = _last_rgb(palette)
        if rgb is not None:
            return rgb
        swatches = display.get("preview_swatches")
        if isinstance(swatches, Mapping):
            rgb = _last_rgb(swatches.get("white"))
            if rgb is not None:
                return rgb
    for key in ("estimated_rgb", "rgb", "color_rgb"):
        rgb = _coerce_rgb(item.get(key))
        if rgb is not None:
            return rgb
    summary = item.get("material_summary")
    if isinstance(summary, Mapping):
        return _coerce_rgb(summary.get("estimated_rgb"))
    return _parse_hex(_normalize_hex(item.get("hex_color") or item.get("hex")))


def _last_rgb(value: Any) -> tuple[int, int, int] | None:
    if not isinstance(value, list) or not value:
        return None
    return _coerce_rgb(value[-1])


def _legacy_hint(lut_name: str, color_mode: str) -> dict[str, Any]:
    return {
        "source_kind": "legacy_single",
        "lut_name": lut_name,
        "color_mode": color_mode,
        "note": "这些字段可传给 lumina_convert_preview。本工具没有执行预览。",
    }


def _extract_list(payload: Any, key: str) -> list[Any]:
    if isinstance(payload, Mapping):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    if isinstance(payload, list):
        return payload
    return []


def _is_unreachable(exc: LuminaAPIError) -> bool:
    if exc.status_code is not None:
        return False
    message = str(exc)
    return "无法连接" in message or "python api_server.py" in message


def _coverage_distance(mode: ModeSpec, rgb: tuple[int, int, int]) -> float:
    return min(_rgb_distance(rgb, mode.slots[index].rgb) for index in _candidate_indexes(mode, rgb))


def _candidate_indexes(mode: ModeSpec, rgb: tuple[int, int, int]) -> tuple[int, ...]:
    """Low-saturation colors belong on white or black, not on a darker chromatic slot."""

    _hue, sat, _val = _hsv(rgb)
    if sat < 0.16:
        neutrals = tuple(index for index, slot in enumerate(mode.slots) if slot.kind != "chromatic")
        if neutrals:
            return neutrals
    return tuple(range(len(mode.slots)))


def _nearest_slot_index(mode: ModeSpec, rgb: tuple[int, int, int]) -> int:
    indexes = _candidate_indexes(mode, rgb)
    best = indexes[0]
    best_dist = _rgb_distance(rgb, mode.slots[best].rgb)
    for index in indexes[1:]:
        dist = _rgb_distance(rgb, mode.slots[index].rgb)
        if dist < best_dist:
            best = index
            best_dist = dist
    return best


def _hsv(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    hue, sat, val = colorsys.rgb_to_hsv(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
    return hue * 360.0, sat, val


def _rgb_distance(left: tuple[int, int, int], right: tuple[int, int, int]) -> float:
    return ((left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2 + (left[2] - right[2]) ** 2) ** 0.5


def _hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _clamp_channel(value: float) -> int:
    return max(0, min(255, int(round(value))))


def _normalize_hex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) == 6:
        text = f"#{text}"
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
        except ValueError:
            return None
        return text.lower()
    return None


def _parse_hex(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def _coerce_rgb(value: Any) -> tuple[int, int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        channels: list[int] = []
        for channel in value[:3]:
            if isinstance(channel, bool) or not isinstance(channel, (int, float)):
                return None
            number = int(round(float(channel)))
            if not 0 <= number <= 255:
                return None
            channels.append(number)
        return (channels[0], channels[1], channels[2])
    return None
