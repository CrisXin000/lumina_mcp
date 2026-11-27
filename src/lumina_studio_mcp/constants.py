"""Official enum values copied from Lumina Studio API schemas (for docs / hints).

These strings must match api/schemas in lumina-layer-studio/Lumina-Layers.
They are not independently invented aliases.
"""

from __future__ import annotations

# api.schemas.converter.ColorMode
COLOR_MODES = (
    "BW (Black & White)",
    "4-Color (CMYW)",
    "4-Color (RYBW)",
    "5-Color Extended",
    "6-Color (CMYWGK 1296)",
    "6-Color (RYBWGK 1296)",
    "8-Color Max",
    "Merged",
)

# api.schemas.extractor.CalibrationColorMode
# Note: 5-Color Extended uses a different official string than ColorMode.
CALIBRATION_COLOR_MODES = (
    "BW (Black & White)",
    "4-Color (CMYW)",
    "4-Color (RYBW)",
    "5-Color Extended (1444)",
    "6-Color (CMYWGK 1296)",
    "6-Color (RYBWGK 1296)",
    "8-Color Max",
)

# api.schemas.converter.ModelingMode
MODELING_MODES = ("high-fidelity", "pixel", "vector", "color-card")

# api.schemas.converter.StructureMode
STRUCTURE_MODES = ("Double-sided", "Single-sided")

# api.schemas.lut.LutSourceSelection.source_kind
SOURCE_KINDS = ("legacy_single", "legacy_multi", "native_bundle")

# preview / batch material_source form field
MATERIAL_SOURCES = ("lut", "material_archive")
