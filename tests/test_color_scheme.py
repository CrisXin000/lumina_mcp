"""Local color-scheme suggestions, including an API that is not running."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from lumina_studio_mcp.client import LuminaAPIError
from lumina_studio_mcp.color_scheme import (
    attach_api_mapping,
    build_color_scheme,
    canonical_color_mode,
)
from lumina_studio_mcp.server import lumina_suggest_color_scheme


def _save(path: Path, blocks: list[tuple[tuple[int, int, int], int]], height: int = 40) -> None:
    width = sum(size for _color, size in blocks)
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    assert pixels is not None
    x0 = 0
    for color, size in blocks:
        for x in range(x0, x0 + size):
            for y in range(height):
                pixels[x, y] = color
        x0 += size
    image.save(path)


def _mode(path: Path, **kwargs: object) -> str:
    scheme = build_color_scheme(str(path), **kwargs)  # type: ignore[arg-type]
    return scheme["color_mode"]


def test_red_and_yellow_recommend_rybw(tmp_path: Path) -> None:
    path = tmp_path / "warm.png"
    _save(path, [((200, 30, 40), 40), ((240, 210, 30), 40)])
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "4-Color (RYBW)"
    assert scheme["recommended_color_count"] == 4
    assert scheme["color_mode_source"] == "auto"
    names = {item["name"] for item in scheme["colors"]}
    assert "红" in names
    assert "黄" in names
    by_hex = {item["hex"]: item for item in scheme["colors"]}
    red = next(item for item in scheme["colors"] if item["name"] == "红")
    yellow = next(item for item in scheme["colors"] if item["name"] == "黄")
    assert "左侧" in red["region"]
    assert "右侧" in yellow["region"]
    assert red["role"] == "dominant"
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Red"]["essential"] is True
    assert slots["Yellow"]["essential"] is True
    assert slots["White"]["essential"] is True
    assert slots["White"]["emphasis"] == "base"
    assert by_hex[red["hex"]]["share"] > 0.4


def test_grayscale_recommends_black_and_white(tmp_path: Path) -> None:
    path = tmp_path / "gray.png"
    _save(path, [((128, 128, 128), 32)])
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "BW (Black & White)"
    assert scheme["recommended_color_count"] == 2
    assert scheme["essential_color_count"] == 2
    assert {item["slot"] for item in scheme["slot_mapping"]} == {"White", "Black"}


def test_cmy_image_recommends_cmyw(tmp_path: Path) -> None:
    path = tmp_path / "cmy.png"
    _save(path, [((0, 134, 214), 30), ((236, 0, 140), 30), ((244, 238, 42), 30)])
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "4-Color (CMYW)"
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Cyan"]["essential"] is True
    assert slots["Magenta"]["essential"] is True
    assert slots["Yellow"]["essential"] is True


def test_green_black_and_red_recommend_six_color_rybw(tmp_path: Path) -> None:
    path = tmp_path / "garden.png"
    _save(path, [((220, 20, 60), 50), ((0, 174, 66), 30), ((0, 0, 0), 20)])
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "6-Color (RYBWGK 1296)"
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Red"]["essential"] is True
    assert slots["Green"]["essential"] is True
    assert slots["Black"]["essential"] is True


def test_red_and_sky_blue_stays_on_four_color(tmp_path: Path) -> None:
    """Official cyan is close to the RYBW blue slot, so four filaments are enough."""

    path = tmp_path / "split.png"
    _save(path, [((220, 20, 60), 40), ((0, 134, 214), 40)])
    assert _mode(path) == "4-Color (RYBW)"


def test_wide_palette_recommends_eight_color(tmp_path: Path) -> None:
    path = tmp_path / "wide.png"
    _save(
        path,
        [
            ((0, 134, 214), 20),
            ((236, 0, 140), 20),
            ((193, 46, 31), 20),
            ((10, 41, 137), 20),
            ((0, 174, 66), 20),
        ],
    )
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "8-Color Max"
    assert scheme["recommended_color_count"] == 8
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Cyan"]["essential"] is True
    assert slots["Magenta"]["essential"] is True
    assert slots["Red"]["essential"] is True
    assert slots["Deep Blue"]["essential"] is True
    assert slots["Green"]["essential"] is True


def test_primary_colors_with_black_recommend_five_color(tmp_path: Path) -> None:
    path = tmp_path / "poster.png"
    _save(
        path,
        [
            ((220, 20, 60), 40),
            ((244, 238, 42), 20),
            ((0, 100, 240), 20),
            ((0, 0, 0), 20),
        ],
    )
    scheme = build_color_scheme(str(path))
    assert scheme["color_mode"] == "5-Color Extended"
    assert scheme["recommended_color_count"] == 5


def test_bright_blue_stays_on_four_color(tmp_path: Path) -> None:
    path = tmp_path / "blue.png"
    _save(path, [((0, 100, 240), 40)])
    assert _mode(path) == "4-Color (RYBW)"


def test_max_colors_does_not_change_mode(tmp_path: Path) -> None:
    path = tmp_path / "garden.png"
    _save(path, [((220, 20, 60), 50), ((0, 174, 66), 30), ((0, 0, 0), 20)])
    scheme = build_color_scheme(str(path), max_colors=2)
    assert scheme["color_mode"] == "6-Color (RYBWGK 1296)"
    assert len(scheme["colors"]) == 2
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Black"]["essential"] is True


def test_user_can_force_official_mode(tmp_path: Path) -> None:
    path = tmp_path / "red.png"
    _save(path, [((220, 20, 60), 20)])
    scheme = build_color_scheme(str(path), color_mode="4-Color (CMYW)")
    assert scheme["color_mode"] == "4-Color (CMYW)"
    assert scheme["color_mode_source"] == "user"
    slots = {item["slot"]: item for item in scheme["slot_mapping"]}
    assert slots["Magenta"]["essential"] is True
    assert any("4-Color (RYBW)" in note for note in scheme["notes"])


def test_legacy_alias_normalizes_to_official_mode(tmp_path: Path) -> None:
    path = tmp_path / "red.png"
    _save(path, [((220, 20, 60), 16)])
    scheme = build_color_scheme(str(path), color_mode="RYBW")
    assert scheme["color_mode"] == "4-Color (RYBW)"
    assert canonical_color_mode("4-Color") == "4-Color (RYBW)"
    assert canonical_color_mode("CMYWGK") == "6-Color (CMYWGK 1296)"


def test_unknown_color_mode_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "red.png"
    _save(path, [((220, 20, 60), 8)])
    with pytest.raises(LuminaAPIError, match="官方"):
        build_color_scheme(str(path), color_mode="rainbow")


def test_missing_file_matches_other_tools() -> None:
    with pytest.raises(LuminaAPIError, match="本地文件不存在"):
        build_color_scheme("/tmp/this-scheme-image-does-not-exist.png")


def test_non_image_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "notes.png"
    path.write_text("not an image", encoding="utf-8")
    with pytest.raises(LuminaAPIError, match="无法把该文件当作图像读取"):
        build_color_scheme(str(path))


def test_svg_is_not_treated_as_a_photo(tmp_path: Path) -> None:
    path = tmp_path / "art.svg"
    path.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    with pytest.raises(LuminaAPIError, match="光栅图像"):
        build_color_scheme(str(path))


class _FakeClient:
    def __init__(self, *, fail: str | None = None) -> None:
        self.base_url = "http://127.0.0.1:8000"
        self.fail = fail
        self.calls: list[str] = []

    def list_luts(self) -> dict:
        self.calls.append("list")
        if self.fail == "down":
            raise LuminaAPIError(
                "无法连接本机 Lumina Studio API（http://127.0.0.1:9）。请先运行 python api_server.py"
            )
        if self.fail == "list":
            raise LuminaAPIError("Lumina Studio API 返回 HTTP 500：boom", status_code=500)
        return {
            "luts": [
                {"name": "Bambu RYBW", "color_mode": "4-Color", "path": "lut/rybw"},
                {"name": "Bambu CMYW", "color_mode": "4-Color (CMYW)", "path": "lut/cmyw"},
            ]
        }

    def lut_info(self, name: str) -> dict:
        self.calls.append(f"info:{name}")
        return {
            "name": name,
            "color_mode": "4-Color (RYBW)",
            "color_count": 4,
            "palette": [
                {"color": "White", "material": "PLA White", "hex_color": "#FFFFFF", "color_name": "白"},
                {"color": "Red", "material": "PLA Red", "hex_color": "#DC143C", "color_name": "红"},
                {"color": "Yellow", "material": "PLA Yellow", "hex_color": "#F4EE2A", "color_name": "黄"},
                {"color": "Blue", "material": "PLA Blue", "hex_color": "#0064F0", "color_name": "蓝"},
            ],
        }

    def lut_catalog(self) -> dict:
        self.calls.append("catalog")
        return {
            "legacy_groups": [],
            "native_brand_groups": [
                {
                    "material_type": "PLA",
                    "vendor": "Bambu",
                    "display_name": "Bambu PLA",
                    "default_db_names": ["rybw.json"],
                    "db_options": [
                        {"name": "rybw.json", "color_mode": "4-Color (RYBW)", "path": "db/rybw"},
                        {"name": "cmyw.json", "color_mode": "4-Color (CMYW)", "path": "db/cmyw"},
                    ],
                }
            ],
        }

    def list_gradient_card_materials(self) -> dict:
        self.calls.append("materials")
        return {
            "materials": [
                {
                    "directory_name": "bambu/red",
                    "material_name": "PLA Red",
                    "brand": "Bambu",
                    "material_type": "PLA",
                    "display": {"palette_rgb": [[80, 10, 10], [210, 30, 50]]},
                },
                {
                    "directory_name": "bambu/yellow",
                    "material_name": "PLA Yellow",
                    "brand": "Bambu",
                    "display": {"preview_swatches": {"white": [[250, 230, 40]]}},
                },
                {
                    "directory_name": "bambu/white",
                    "material_name": "PLA White",
                    "brand": "Bambu",
                    "estimated_rgb": [250, 250, 250],
                },
                {
                    "directory_name": "bambu/blue",
                    "material_name": "PLA Blue",
                    "brand": "Bambu",
                    "hex_color": "#0064F0",
                },
            ]
        }


def test_api_mapping_uses_existing_lut_and_material_fields(tmp_path: Path) -> None:
    path = tmp_path / "warm.png"
    _save(path, [((220, 20, 60), 30), ((244, 238, 42), 30)])
    scheme = build_color_scheme(str(path))
    client = _FakeClient()
    api = attach_api_mapping(client, scheme)
    assert api["reachable"] is True
    assert api["preview_generated"] is False
    assert api["generate_succeeded"] is False
    assert api["matched_lut_count"] == 1
    assert api["matched_luts"][0]["lut_name"] == "Bambu RYBW"
    assert api["matched_luts"][0]["preview_hint"]["source_kind"] == "legacy_single"
    assert api["matched_luts"][0]["palette"][1]["maps_to_slot"] == "Red"
    assert api["native_sources"][0]["db_names"] == ["rybw.json"]
    assert api["native_sources"][0]["preview_hint"]["vendor"] == "Bambu"
    by_slot = {item["slot"]: item for item in api["slot_materials"]}
    assert by_slot["Red"]["directory_name"] == "bambu/red"
    assert by_slot["Yellow"]["material_name"] == "PLA Yellow"
    assert by_slot["White"]["hex"] == "#fafafa"
    hint = api["material_archive_hint"]
    assert hint["material_source"] == "material_archive"
    assert hint["selected_materials"] == [
        "bambu/white",
        "bambu/red",
        "bambu/yellow",
        "bambu/blue",
    ]
    assert "preview" not in client.calls
    assert "GET /api/convert/preview" not in api["endpoints_called"]


def test_api_down_keeps_the_scheme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "warm.png"
    _save(path, [((200, 30, 40), 24), ((240, 210, 30), 24)])
    monkeypatch.setenv("LUMINA_API_BASE_URL", "http://127.0.0.1:9")
    result = lumina_suggest_color_scheme(str(path))
    assert result["ok"] is True
    assert result["color_mode"] == "4-Color (RYBW)"
    assert result["colors"]
    api = result["api"]
    assert api["reachable"] is False
    assert api["preview_generated"] is False
    assert api["generate_succeeded"] is False
    assert "python api_server.py" in api["error"]
    assert api["matched_luts"] == []


def test_http_error_does_not_claim_the_api_is_down(tmp_path: Path) -> None:
    path = tmp_path / "red.png"
    _save(path, [((220, 20, 60), 12)])
    scheme = build_color_scheme(str(path))
    api = attach_api_mapping(_FakeClient(fail="list"), scheme)
    assert api["reachable"] is True
    assert api["preview_generated"] is False
    assert "500" in api["error"]


def test_tool_rejects_a_bad_max_colors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "red.png"
    _save(path, [((220, 20, 60), 8)])
    monkeypatch.setenv("LUMINA_API_BASE_URL", "http://127.0.0.1:9")
    result = lumina_suggest_color_scheme(str(path), max_colors=0)
    assert result["ok"] is False
    assert "max_colors" in result["error"]
