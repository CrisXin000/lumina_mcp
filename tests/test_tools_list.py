"""Verify MCP tools/list without calling generate against a live API."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

from lumina_studio_mcp.server import lumina_health, mcp

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TOOLS = {
    "lumina_health",
    "lumina_list_printers",
    "lumina_get_settings",
    "lumina_save_settings",
    "lumina_list_luts",
    "lumina_get_lut_catalog",
    "lumina_get_lut_info",
    "lumina_get_lut_colors",
    "lumina_upload_lut",
    "lumina_merge_luts",
    "lumina_compare_luts",
    "lumina_suggest_color_scheme",
    "lumina_convert_preview",
    "lumina_convert_generate",
    "lumina_convert_batch",
    "lumina_replace_color",
    "lumina_replace_colors_batch",
    "lumina_merge_colors",
    "lumina_download_file",
    "lumina_calibration_generate",
    "lumina_extractor_extract",
    "lumina_extractor_manual_fix",
    "lumina_extractor_confirm_palette",
    "lumina_extractor_install_lut",
}


def test_expected_tools_are_registered() -> None:
    tools = {tool.name for tool in asyncio.run(mcp.list_tools())}
    assert tools == EXPECTED_TOOLS


def test_stdio_tools_list() -> None:
    """Launch the server over stdio and call tools/list via the official client."""

    async def _run() -> list[str]:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "lumina_studio_mcp"],
            cwd=str(ROOT),
        )
        async with Client(params) as client:
            result = await client.list_tools()
            return [tool.name for tool in result.tools]

    names = asyncio.run(_run())
    assert set(names) == EXPECTED_TOOLS


def test_health_tool_when_api_is_down(monkeypatch) -> None:
    """Do not pretend convert/generate succeeded; health must fail clearly."""

    monkeypatch.setenv("LUMINA_API_BASE_URL", "http://127.0.0.1:9")
    result = lumina_health()
    assert result.get("ok") is False
    assert "python api_server.py" in result.get("error", "")
