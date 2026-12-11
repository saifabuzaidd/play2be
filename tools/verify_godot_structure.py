#!/usr/bin/env python3
"""Static integrity checks for the Play2Be Godot project layout.

Run from any working directory:
    python tools/verify_godot_structure.py

This script deliberately has no third-party dependencies and does not modify files.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CLIENT_ROOT = REPO_ROOT / "apps" / "godot-client"
CONTRACTS_ROOT = REPO_ROOT / "packages" / "contracts"
REGISTRY_PATH = CONTRACTS_ROOT / "prefab_registry.json"
ITEM_REGISTRY_PATH = CLIENT_ROOT / "scripts" / "core" / "item_registry.gd"

TEXT_SUFFIXES = {
    ".gd", ".tscn", ".tres", ".gdshader", ".gdshaderinc", ".import",
    ".godot", ".cfg", ".json", ".cs", ".md",
}
GODOT_TEXT_SUFFIXES = TEXT_SUFFIXES - {".md", ".json"}
RES_PATH_RE = re.compile(r"[\"'](res://[^\"']+)[\"']")
UID_RE = re.compile(r"uid://[A-Za-z0-9]+")
CLASS_NAME_RE = re.compile(r"^\s*class_name\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.MULTILINE)
CLASS_REF_RES = (
    re.compile(r"\bextends\s+([A-Z][A-Za-z0-9_]*)"),
    re.compile(r"\bas\s+([A-Z][A-Za-z0-9_]*)"),
    re.compile(r"(?<![.\w])(?:var\s+\w+\s*:\s*|const\s+\w+\s*:\s*|\)\s*->\s*)([A-Z][A-Za-z0-9_]*)"),
    re.compile(r"\b([A-Z][A-Za-z0-9_]*)\.new\s*\("),
)

# Built-in Godot classes and common engine value/utility types. Project/plugin
# class_name declarations are discovered from the scripts themselves.
ENGINE_TYPES = set("""
AABB AESContext AcceptDialog Animation AnimationLibrary AnimationMixer AnimationNode
AnimationNodeStateMachine AnimationNodeStateMachinePlayback AnimationPlayer AnimationTree
AnimatedSprite2D AnimatedSprite3D Area2D Area3D Array ArrayMesh AtlasTexture AudioEffect
AudioEffectSpectrumAnalyzer AudioListener2D AudioListener3D AudioServer AudioStream AudioStreamWAV
AudioStreamPlayer AudioStreamPlayer2D AudioStreamPlayer3D BackBufferCopy Basis BitMap BoxMesh
BoxShape3D CenterContainer CollisionShape3D Crypto CryptoObject CylinderMesh GPUParticles3D HSeparator HTTPRequest LineEdit MultiMesh MultiMeshInstance3D
OmniLight3D PanelContainer ProgressBar QuadMesh SpringArm3D StyleBoxEmpty StyleBoxFlat TorusMesh Variant
Bone2D BoneAttachment3D Button Callable Camera2D Camera3D CanvasItem CanvasLayer CanvasModulate
CharacterBody2D CharacterBody3D CheckBox CheckButton ClassDB CodeEdit Color ColorPicker
ColorRect ConcavePolygonShape3D ConfigFile ConfirmationDialog Control ConvexPolygonShape3D
CPUParticles2D CPUParticles3D Curve Curve2D Curve3D CurveTexture DirAccess Dictionary
DirectionalLight2D DirectionalLight3D DisplayServer EditorInterface EditorPlugin Engine
Environment Error Expression FastNoiseLite FileAccess Font FontFile FontVariation GDScript
GDScriptFunctionState Generic6DOFJoint3D GeometryInstance3D Gradient GradientTexture1D
GradientTexture2D GraphEdit GraphNode GridContainer HashingContext HBoxContainer HFlowContainer HeightMapShape3D
HingeJoint3D Image ImageTexture Input InputEvent InputEventAction InputEventKey InputEventMouse
InputEventMouseButton InputEventMouseMotion InputEventScreenDrag InputEventScreenTouch InputMap
InstancePlaceholder IntegerParameter Joint2D Joint3D JSON Label Label3D Light2D Light3D LightmapGI
Line2D Line3D LinkButton MainLoop MarginContainer Marker2D Marker3D Material MenuBar Mesh
MeshInstance2D MeshInstance3D MethodTweener MobileVRInterface MultiMesh MultiMeshInstance2D
MultiMeshInstance3D Mutex Node Node2D Node3D NodePath Noise NoiseTexture2D Object OS OptionButton
PackedByteArray PackedColorArray PackedDataContainer PackedFloat32Array PackedFloat64Array
PackedInt32Array PackedInt64Array PackedScene PackedStringArray PackedVector2Array PackedVector3Array
PackedVector4Array PacketPeerUDP ParallaxBackground ParallaxLayer Path2D Path3D PathFollow2D
PathFollow3D PhysicalBone3D PhysicsBody2D PhysicsBody3D PhysicsDirectSpaceState2D
PhysicsDirectSpaceState3D PhysicsRayQueryParameters2D PhysicsRayQueryParameters3D PinJoint2D
PinJoint3D Plane PlaneMesh PointLight2D PointLight3D Polygon2D Polygon3D Popup PopupMenu
PrimitiveMesh PrismMesh ProceduralSkyMaterial ProjectSettings PropertyTweener QuadMesh Quaternion
RandomNumberGenerator RayCast2D RayCast3D RayShape3D RectangleShape2D RefCounted RegEx
RemoteTransform2D RemoteTransform3D RenderingServer Resource ResourceFormatLoader ResourceLoader
RichTextLabel RigidBody2D RigidBody3D SceneTree Script ScrollContainer Semaphore SeparationRayShape3D
Shader ShaderMaterial Shape2D Shape3D Skeleton2D Skeleton3D Skin Slider SoftBody3D SphereMesh
SphereShape3D SpinBox SplitContainer SpringArm3D Sprite2D Sprite3D StandardMaterial3D StaticBody2D
StaticBody3D String StringName SubViewport SubViewportContainer SurfaceTool SyntaxHighlighter TabBar
TabContainer TextEdit Texture Texture2D Texture2DArray Texture3D TextureButton TextureProgressBar
Theme Thread TileMap TileMapLayer TileSet Time Timer Transform2D Transform3D Tree TreeItem TriangleMesh
Tween UDPServer VBoxContainer VFlowContainer Vector2 Vector2i Vector3 Vector3i Vector4 Vector4i
VehicleBody3D VehicleWheel3D VideoStreamPlayer Viewport ViewportTexture VisibleOnScreenEnabler2D
VisibleOnScreenEnabler3D VisibleOnScreenNotifier2D VisibleOnScreenNotifier3D VisualInstance3D
VoxelGI Window World2D World3D WorldEnvironment XRInterface XMLParser YSort ZIPPacker ZIPReader bool float int
null void
""".split())


def project_files(root: Path, suffixes: set[str]) -> list[Path]:
    excluded = {".godot", ".git", "node_modules", ".work", "__pycache__"}
    result: list[Path] = []
    if not root.exists():
        return result
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        if any(part in excluded for part in path.relative_to(root).parts):
            continue
        result.append(path)
    return result


def mask_comments_and_strings(source: str) -> str:
    """Replace comments/string contents with spaces while preserving newlines."""
    out = list(source)
    i = 0
    state = "normal"
    quote = ""
    while i < len(source):
        if state == "normal":
            if source.startswith('"""', i) or source.startswith("'''", i):
                quote = source[i : i + 3]
                for j in range(i, i + 3):
                    if source[j] != "\n":
                        out[j] = " "
                i += 3
                state = "string"
                continue
            ch = source[i]
            if ch in ('"', "'"):
                quote = ch
                out[i] = " "
                i += 1
                state = "string"
                continue
            if ch == "#":
                out[i] = " "
                i += 1
                state = "comment"
                continue
            i += 1
            continue
        if state == "comment":
            if source[i] == "\n":
                state = "normal"
            else:
                out[i] = " "
            i += 1
            continue
        # In string state, preserve delimiters only to locate the end; mask all content.
        if quote in ('"""', "'''") and source.startswith(quote, i):
            for j in range(i, i + 3):
                if source[j] != "\n":
                    out[j] = " "
            i += 3
            state = "normal"
            continue
        ch = source[i]
        if ch == "\\":
            out[i] = " "
            if i + 1 < len(source):
                if source[i + 1] != "\n":
                    out[i + 1] = " "
                i += 2
            else:
                i += 1
            continue
        if quote in ('"""', "'''"):
            if ch != "\n":
                out[i] = " "
            i += 1
            continue
        if ch == quote:
            out[i] = " "
            i += 1
            state = "normal"
            continue
        if ch != "\n":
            out[i] = " "
        i += 1
    return "".join(out)


def relative(path: Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


CONTRACT_FILES = ["prefab_registry.json", "landmarks.json", "capabilities_manifest.json", "quest_schema.json", "telemetry_schema.json"]


def run_checks() -> tuple[list[str], list[str], Counter[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    stats: Counter[str] = Counter()
    if not CLIENT_ROOT.is_dir():
        return [f"Godot client directory missing: {CLIENT_ROOT}"], warnings, stats

    godot_text_files = project_files(CLIENT_ROOT, GODOT_TEXT_SUFFIXES)
    repo_json_files = project_files(REPO_ROOT, {".json"})
    stats["Godot text files scanned"] = len(godot_text_files)
    stats["JSON files scanned"] = len(repo_json_files)

    # Parse all JSON documents in the monorepo, including shared contracts and quest data.
    for path in repo_json_files:
        try:
            json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid JSON {relative(path)}: {exc}")

    # Resolve literal res:// paths in Godot text resources and project metadata.
    resource_path_count = 0
    for path in godot_text_files:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            errors.append(f"Cannot read {relative(path)}: {exc}")
            continue
        for match in RES_PATH_RE.finditer(text):
            resource_path_count += 1
            resource_path = match.group(1).replace("\\", "/")
            relative_path = resource_path[len("res://") :]
            target = CLIENT_ROOT.joinpath(*[part for part in relative_path.split("/") if part])
            if not target.exists():
                line = text.count("\n", 0, match.start()) + 1
                errors.append(f"Broken resource path {relative(path)}:{line}: {resource_path}")
    stats["literal res:// references"] = resource_path_count

    # Validate sidecars remain next to a real source resource.
    sidecar_count = 0
    for sidecar in CLIENT_ROOT.rglob("*"):
        if not sidecar.is_file() or sidecar.suffix.lower() not in {".uid", ".import"}:
            continue
        if ".godot" in sidecar.relative_to(CLIENT_ROOT).parts:
            continue
        sidecar_count += 1
        source = sidecar.with_suffix("")
        if not source.is_file():
            errors.append(f"Orphaned sidecar {relative(sidecar)} (expected {relative(source)})")
    stats["UID/import sidecars"] = sidecar_count

    # Check UID references have a surviving declaration in source files or sidecars.
    uid_definitions: set[str] = set()
    uid_references: set[str] = set()
    uid_scan_paths = set(godot_text_files)
    uid_scan_paths.update(
        p for p in CLIENT_ROOT.rglob("*.uid")
        if p.is_file() and ".godot" not in p.relative_to(CLIENT_ROOT).parts
    )
    for path in uid_scan_paths:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        found = UID_RE.findall(text)
        uid_references.update(found)
        if path.suffix.lower() in {".uid", ".import", ".tscn", ".tres"}:
            uid_definitions.update(found)
    unresolved_uids = sorted(uid_references - uid_definitions)
    if unresolved_uids:
        warnings.append(
            "UID tokens not declared in scanned source/sidecars: "
            + ", ".join(unresolved_uids[:12])
            + (" …" if len(unresolved_uids) > 12 else "")
        )
    stats["UID tokens"] = len(uid_references)

    # Validate the shared 30 + 9 canonical whitelist, path types, and IDs.
    try:
        registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8-sig"))
        props = registry.get("props", [])
        voxels = registry.get("voxels", [])
        if len(props) != 30:
            errors.append(f"Registry prop count is {len(props)}; expected 30")
        if len(voxels) != 9:
            errors.append(f"Registry voxel count is {len(voxels)}; expected 9")
        all_entries = props + voxels
        ids = [entry.get("id", "") for entry in all_entries]
        if len(ids) != len(set(ids)):
            errors.append("Registry contains duplicate canonical IDs")
        for entry in props:
            if entry.get("entity_type") != "PROP":
                errors.append(f"Prop has incorrect entity_type: {entry.get('id')}")
            if not entry.get("resource_path", "").endswith(".tscn"):
                errors.append(f"Prop path must target a .tscn: {entry.get('id')}")
        for entry in voxels:
            if entry.get("entity_type") != "VOXEL":
                errors.append(f"Voxel has incorrect entity_type: {entry.get('id')}")
            if not entry.get("resource_path", "").endswith(".tres"):
                errors.append(f"Voxel path must target a .tres: {entry.get('id')}")

        item_source = ITEM_REGISTRY_PATH.read_text(encoding="utf-8-sig")
        if re.search(r"WHITELIST_IDS\s*(:[^=]+)?=\s*\[\s*\"", item_source):
            errors.append("item_registry.gd must load IDs from data/contracts/prefab_registry.json, not hardcode them")
        if "ContractLoader" not in item_source:
            errors.append("item_registry.gd does not use ContractLoader")
        for entry in all_entries:
            if not entry.get("display_name_ar"):
                errors.append(f"Registry entry lacks display_name_ar: {entry.get('id')}")
            target = CLIENT_ROOT / entry.get("resource_path", "res://missing")[len("res://"):]
            if not target.is_file():
                errors.append(f"Registry resource_path missing on disk: {entry.get('id')}")

        # Runtime contracts must be byte-identical copies of packages/contracts.
        runtime_dir = CLIENT_ROOT / "data" / "contracts"
        for name in CONTRACT_FILES:
            src, dst = REPO_ROOT / "packages" / "contracts" / name, runtime_dir / name
            if not src.is_file():
                errors.append(f"Missing canonical contract packages/contracts/{name}")
            elif not dst.is_file() or dst.read_bytes() != src.read_bytes():
                errors.append(f"Runtime contract drift: data/contracts/{name} (run tools/sync_contracts.py)")

        # Capabilities manifest: 14 production modes, handler scripts exist, schema enum agrees.
        manifest = json.loads((REPO_ROOT / "packages" / "contracts" / "capabilities_manifest.json").read_text(encoding="utf-8-sig"))
        modes = manifest.get("modes", [])
        mode_types = [m.get("type") for m in modes]
        if len(mode_types) != 14 or len(set(mode_types)) != 14:
            errors.append(f"capabilities_manifest must define 14 unique modes; found {len(mode_types)}")
        for m in modes:
            hp = m.get("handler_script", "")
            if not hp.startswith("res://scripts/quests/handlers/handler_") or not (CLIENT_ROOT / hp[len("res://"):]).is_file():
                errors.append(f"Handler script missing/misnamed for {m.get('type')}: {hp}")
        schema_text = (REPO_ROOT / "packages" / "contracts" / "quest_schema.json").read_text(encoding="utf-8-sig")
        for mt in mode_types:
            if f'"{mt}"' not in schema_text:
                errors.append(f"quest_schema.json does not mention manifest mode {mt}")
        for gd in (CLIENT_ROOT / "scripts" / "quests" / "handlers").glob("*.gd"):
            if "DirAccess" in gd.read_text(encoding="utf-8-sig"):
                errors.append(f"DirAccess is forbidden in handler loading: {relative(gd)}")
        preset = (CLIENT_ROOT / "export_presets.cfg").read_text(encoding="utf-8-sig")
        if "*.json" not in preset:
            errors.append("export_presets.cfg must include *.json")
        for must in ("data/network_config.json", "worlds/dlc_packs/dlc_manifest.json", "scenes/ui/MainMenu.tscn", "scenes/ui/LoadingScreen.tscn"):
            if not (CLIENT_ROOT / must).is_file():
                errors.append(f"Missing required client file: {must}")
        netcfg = (CLIENT_ROOT / "data" / "network_config.json").read_text(encoding="utf-8")
        if len([l for l in netcfg.splitlines() if l.strip()]) != 1:
            errors.append("network_config.json must be a single line")
        errors.extend(sprint_a_checks(stats))
        stats["registry props"] = len(props)
        stats["registry voxels"] = len(voxels)
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError) as exc:
        errors.append(f"Cannot validate prefab registry: {exc}")

    # Verify project startup/plugin paths.
    project_path = CLIENT_ROOT / "project.godot"
    try:
        project_text = project_path.read_text(encoding="utf-8-sig")
        main_scene = re.search(r'^run/main_scene\s*=\s*"([^"]+)"', project_text, re.MULTILINE)
        if not main_scene:
            errors.append("project.godot is missing run/main_scene")
        elif not (CLIENT_ROOT / main_scene.group(1).removeprefix("res://")).is_file():
            errors.append(f"Configured main scene is missing: {main_scene.group(1)}")
        plugin_paths = re.findall(r'"(res://addons/[^\"]+\.cfg)"', project_text)
        for plugin_path in plugin_paths:
            if not (CLIENT_ROOT / plugin_path.removeprefix("res://")).is_file():
                errors.append(f"Configured plugin file is missing: {plugin_path}")
    except (OSError, UnicodeError) as exc:
        errors.append(f"Cannot read project.godot: {exc}")

    # Catch old locations and casing conventions that should no longer be used.
    stale_fragments = (
        "res://assets/props_scenes/", "res://scripts/voxel/definitions/",
        "res://scripts/environment/", "res://scripts/interactables/",
        "res://scripts/world/", "res://scenes/player/", "res://demo/",
        "res://kenney_nature_kit/", "res://EnvironmentBaker.gd",
        "res://TargetMarker.gd", "res://start_menu.gd",
    )
    for path in godot_text_files:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for fragment in stale_fragments:
            if fragment in text:
                errors.append(f"Legacy path remains in {relative(path)}: {fragment}")

    # Lightweight GDScript structure checks: balanced delimiters, class_name
    # uniqueness, declared custom types, and literal load/preload integrity.
    script_files = project_files(CLIENT_ROOT, {".gd"})
    class_names: dict[str, Path] = {}
    local_symbols: set[str] = set()
    script_sources: dict[Path, str] = {}
    for path in script_files:
        try:
            source = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            errors.append(f"Cannot read GDScript {relative(path)}: {exc}")
            continue
        script_sources[path] = source
        for class_name in CLASS_NAME_RE.findall(source):
            previous = class_names.get(class_name)
            if previous is not None and previous != path:
                errors.append(
                    f"Duplicate class_name {class_name}: {relative(previous)} and {relative(path)}"
                )
            class_names[class_name] = path
        local_symbols.update(re.findall(r"^\s*enum\s+([A-Z][A-Za-z0-9_]*)", source, re.MULTILINE))
        local_symbols.update(re.findall(r"^\s*const\s+([A-Z][A-Za-z0-9_]*)\s*:?=\s*(?:preload|load)\s*\(", source, re.MULTILINE))

        masked = mask_comments_and_strings(source)
        stack: list[tuple[str, int]] = []
        matching = {")": "(", "]": "[", "}": "{"}
        line = 1
        for char in masked:
            if char == "\n":
                line += 1
            elif char in "([{":
                stack.append((char, line))
            elif char in ")]}" :
                if not stack or stack[-1][0] != matching[char]:
                    errors.append(f"Unbalanced {char} in {relative(path)}:{line}")
                    break
                stack.pop()
        else:
            if stack:
                opener, opener_line = stack[-1]
                errors.append(f"Unclosed {opener} in {relative(path)}:{opener_line}")

    known_classes = ENGINE_TYPES | set(class_names) | local_symbols
    for path, source in script_sources.items():
        relative_parts = path.relative_to(CLIENT_ROOT).parts
        if "addons" in relative_parts or "demos" in relative_parts:
            continue
        masked = mask_comments_and_strings(source)
        for pattern in CLASS_REF_RES:
            for class_ref in pattern.findall(masked):
                if class_ref not in known_classes:
                    errors.append(f"Unresolved class/type reference {class_ref} in {relative(path)}")
        for match in re.finditer(r"\b(?:preload|load)\s*\(\s*\"(res://[^\"]+)\"", source):
            target = CLIENT_ROOT / match.group(1).removeprefix("res://")
            if not target.exists():
                line = source.count("\n", 0, match.start()) + 1
                errors.append(f"Broken load/preload in {relative(path)}:{line}: {match.group(1)}")
    stats["GDScript files"] = len(script_files)
    stats["declared class_name symbols"] = len(class_names)

    # Enforce filename conventions for project-authored scenes/scripts/data.
    for path in project_files(CLIENT_ROOT, {".tscn"}):
        if "prefabs" in path.relative_to(CLIENT_ROOT).parts and not re.fullmatch(r"[A-Z][A-Za-z0-9]*", path.stem):
            errors.append(f"Prefab scene filename is not PascalCase: {relative(path)}")
    for path in script_files:
        rel_parts = path.relative_to(CLIENT_ROOT).parts
        if "addons" not in rel_parts and "demos" not in rel_parts and not re.fullmatch(r"[a-z0-9_]+", path.stem):
            errors.append(f"Project script filename is not snake_case: {relative(path)}")
    for path in project_files(CLIENT_ROOT, {".json"}):
        rel_parts = path.relative_to(CLIENT_ROOT).parts
        if "addons" not in rel_parts and not re.fullmatch(r"[a-z0-9_]+", path.stem):
            errors.append(f"Project data filename is not snake_case: {relative(path)}")

    return errors, warnings, stats



def sprint_a_checks(stats: dict) -> list[str]:
    """Curriculum units, audio/dlc manifests, export filters and runtime DirAccess scope."""
    errs: list[str] = []
    contracts = REPO_ROOT / "packages" / "contracts"
    mode_types = {m["type"] for m in json.loads((contracts / "capabilities_manifest.json").read_text(encoding="utf-8-sig"))["modes"]}
    landmarks = set(json.loads((contracts / "landmarks.json").read_text(encoding="utf-8-sig"))["landmarks"])
    reg = json.loads((contracts / "prefab_registry.json").read_text(encoding="utf-8-sig"))
    assets = {e["id"] for e in reg["props"]} | {e["id"] for e in reg["voxels"]}
    unit_count = 0
    for gid in ("g4", "g5", "g6", "g7"):
        doc = json.loads((REPO_ROOT / "packages" / "curriculum" / f"{gid}.json").read_text(encoding="utf-8-sig"))
        subjects = {s["subject_id"]: s for s in doc.get("subjects", [])}
        if set(subjects) != {"sci", "math", "soc", "ict"}:
            errs.append(f"curriculum {gid}: subjects must be sci/math/soc/ict")
        for sid, s in subjects.items():
            if not s.get("units"):
                errs.append(f"curriculum {gid}/{sid}: units must be non-empty")
            for u in s.get("units", []):
                unit_count += 1
                if not set(u.get("objective_types", [])) <= mode_types:
                    errs.append(f"curriculum {u.get('unit_id')}: unknown objective type")
                if not set(u.get("landmark_ids", [])) <= landmarks:
                    errs.append(f"curriculum {u.get('unit_id')}: unknown landmark")
                if not set(u.get("asset_ids", [])) <= assets:
                    errs.append(f"curriculum {u.get('unit_id')}: unknown asset")
    stats["curriculum units"] = unit_count
    audio = json.loads((contracts / "audio_manifest.json").read_text(encoding="utf-8-sig"))
    acts = audio.get("actions", {})
    if len(acts) != 10:
        errs.append(f"audio_manifest must define 10 actions; found {len(acts)}")
    dlc = json.loads((contracts / "dlc_manifest.json").read_text(encoding="utf-8-sig"))
    worlds = dlc.get("worlds", [])
    statuses = [w.get("status") for w in worlds]
    if statuses.count("active") != 1 or statuses.count("coming_soon") != 3:
        errs.append(f"dlc_manifest must have 1 active + 3 coming_soon worlds; found {statuses}")
    preset = (CLIENT_ROOT / "export_presets.cfg").read_text(encoding="utf-8-sig")
    if 'include_filter="*.json"' not in preset:
        errs.append('export_presets.cfg include_filter must contain "*.json"')
    for gd in (CLIENT_ROOT / "scripts").rglob("*.gd"):
        for n, line in enumerate(gd.read_text(encoding="utf-8-sig").splitlines(), 1):
            if "DirAccess" in line and not line.strip().startswith("#"):
                if "user://" not in line:
                    errs.append(f"DirAccess outside user:// in {gd.relative_to(CLIENT_ROOT)}:{n}")
    return errs


def main() -> int:
    errors, warnings, stats = run_checks()
    print("Play2Be Godot integrity verification")
    print(f"Repository: {REPO_ROOT}")
    for key in sorted(stats):
        print(f"{key}: {stats[key]}")
    for warning in warnings:
        print(f"WARNING: {warning}")
    if errors:
        print(f"FAIL: {len(errors)} issue(s)")
        for error in errors:
            print(f" - {error}")
        return 1
    print("PASS: resource paths, sidecars, JSON, canonical registry, and static GDScript checks are consistent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
