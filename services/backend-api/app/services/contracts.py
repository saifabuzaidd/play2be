"""Loads the shared contracts in ``packages/contracts`` (schema, landmarks, 39-asset registry)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings

SKILL_KEYS: tuple[str, ...] = ("engineering", "logic", "creativity", "mathematics", "planning")

def _manifest_types() -> frozenset[str]:
    """Objective modes come from packages/contracts/capabilities_manifest.json (single source of truth)."""
    doc = json.loads((get_settings().contracts_dir / "capabilities_manifest.json").read_text(encoding="utf-8"))
    return frozenset(m["type"] for m in doc["modes"] if m.get("status", "production") == "production")


ENGINE_OBJECTIVE_TYPES: frozenset[str] = _manifest_types()


def normalize_id(raw_id: Any) -> str:
    """Mirror of the Godot ``normalize_id`` contract (lower-case, no extension, no _voxel/_prop suffix)."""
    text = str(raw_id or "").strip().replace("\\", "/")
    text = text.rsplit("/", 1)[-1]
    if "." in text:
        text = text.rsplit(".", 1)[0]
    text = text.lower()
    for suffix in ("_voxel", "_prop"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text


@dataclass(frozen=True)
class Contracts:
    schema: dict[str, Any]
    landmarks: dict[str, dict[str, Any]]
    default_landmark_id: str
    offset_min: float
    offset_max: float
    primary_min: float
    primary_max: float
    props: dict[str, str]  # normalized id -> canonical id as written in the prompt whitelist
    voxels: dict[str, str]

    def canonical(self, raw_id: Any) -> tuple[str, str] | None:
        """Return (canonical_id, kind) where kind is 'PROP' or 'VOXEL', or None if not whitelisted."""
        key = normalize_id(raw_id)
        if key in self.voxels:
            return self.voxels[key], "VOXEL"
        if key in self.props:
            return self.props[key], "PROP"
        return None


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def get_contracts() -> Contracts:
    directory = get_settings().contracts_dir
    schema = _read_json(directory / "quest_schema.json")
    landmark_doc = _read_json(directory / "landmarks.json")
    registry = _read_json(directory / "prefab_registry.json")

    props: dict[str, str] = {}
    for entry in registry.get("props", []):
        # Canonical spelling comes from the scene filename stem (e.g. crops_dirtSingle) when available.
        canonical = entry.get("canonical_id") or entry["id"]
        props[normalize_id(entry["id"])] = canonical
    voxels = {normalize_id(e["id"]): normalize_id(e["id"]) for e in registry.get("voxels", [])}

    bounds = landmark_doc.get("offset_bounds", {})
    return Contracts(
        schema=schema,
        landmarks=landmark_doc["landmarks"],
        default_landmark_id=landmark_doc.get("default_landmark_id", "tent_spawn"),
        offset_min=float(bounds.get("min", -10.0)),
        offset_max=float(bounds.get("max", 10.0)),
        primary_min=float(bounds.get("primary_target_min", -4.0)),
        primary_max=float(bounds.get("primary_target_max", 4.0)),
        props=props,
        voxels=voxels,
    )
