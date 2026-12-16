"""Scan Java source for upgrade findings."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

CATEGORIES = {
    "server_internals",
    "legacy_material",
    "legacy_item_data",
    "removed_api",
    "deprecated_api",
    "version_parsing",
    "build_metadata",
    "file_path",
    "parse_error",
}

SEVERITIES = {"error", "warning", "info"}


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    category: str
    severity: str
    symbol: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_LEGACY_MATERIALS = {
    # common 1.12-era names removed/renamed in 1.13 flattening (starter set; rules expand later)
    "WOOL",
    "INK_SACK",
    "STAINED_GLASS",
    "STAINED_GLASS_PANE",
    "STAINED_CLAY",
    "CARPET",
    "BANNER",
    "SKULL_ITEM",
    "MONSTER_EGG",
    "RECORD_3",
    "RECORD_4",
    "RECORD_5",
    "RECORD_6",
    "RECORD_7",
    "RECORD_8",
    "RECORD_9",
    "RECORD_10",
    "RECORD_11",
    "RECORD_12",
    "WORKBENCH",
    "WATCH",
    "YELLOW_FLOWER",
    "RED_ROSE",
    "DOUBLE_PLANT",
    "LONG_GRASS",
    "DEAD_BUSH",
    "WATER_LILY",
    "SAPLING",
    "WOOD",
    "LOG",
    "LEAVES",
    "LEAVES_2",
    "RAW_FISH",
    "COOKED_FISH",
    "SULPHUR",
    "SEEDS",
    "CROPS",
    "POTATO",
    "CARROT",
    "MELON_BLOCK",
    "PUMPKIN_STEM",
    "MELON_STEM",
    "NETHER_WARTS",
    "DIODE",
    "DIODE_BLOCK_OFF",
    "DIODE_BLOCK_ON",
    "REDSTONE_COMPARATOR",
    "REDSTONE_COMPARATOR_OFF",
    "REDSTONE_COMPARATOR_ON",
    "REDSTONE_TORCH_OFF",
    "REDSTONE_TORCH_ON",
    "PISTON_BASE",
    "PISTON_STICKY_BASE",
    "PISTON_EXTENSION",
    "PISTON_MOVING_PIECE",
    "THIN_GLASS",
    "IRON_FENCE",
    "STONE_PLATE",
    "WOOD_PLATE",
    "GOLD_PLATE",
    "IRON_PLATE",
    "STONE_BUTTON",
    "WOOD_BUTTON",
    "TRAP_DOOR",
    "FENCE_GATE",
    "NETHER_FENCE",
    "SMOOTH_BRICK",
    "SMOOTH_STAIRS",
    "COBBLE_WALL",
    "STEP",
    "DOUBLE_STEP",
    "WOOD_STEP",
    "WOOD_DOUBLE_STEP",
    "STONE_SLAB2",
    "DOUBLE_STONE_SLAB2",
    "PURPUR_DOUBLE_SLAB",
    "HUGE_MUSHROOM_1",
    "HUGE_MUSHROOM_2",
    "DRAGONS_BREATH",
    "ENDER_PORTAL_FRAME",
    "EYE_OF_ENDER",
    "HARD_CLAY",
    "BURNING_FURNACE",
    "SNOW_BLOCK",
    "SOIL",
    "MYCEL",
    "GRASS",
    "SUGAR_CANE_BLOCK",
    "CAULDRON_ITEM",
    "BREWING_STAND_ITEM",
    "FLOWER_POT_ITEM",
    "SKULL",
    "FIREWORK",
    "FIREWORK_CHARGE",
    "LEASH",
    "NETHER_BRICK_ITEM",
    "NETHER_STALK",
    "PORK",
    "GRILLED_PORK",
    "CLAY_BRICK",
    "EXP_BOTTLE",
    "EMPTY_MAP",
    "BOOK_AND_QUILL",
    "MONSTER_EGGS",
    "COMMAND",
    "COMMAND_MINECART",
    "STORAGE_MINECART",
    "POWERED_MINECART",
    "EXPLOSIVE_MINECART",
    "HOPPER_MINECART",
    "GOLD_BARDING",
    "IRON_BARDING",
    "DIAMOND_BARDING",
    "BED_BLOCK",
    "SIGN_POST",
    "WALL_SIGN",
    "STANDING_BANNER",
    "WALL_BANNER",
    "DAYLIGHT_DETECTOR_INVERTED",
    "SILVERFISH_BLOCK",
    "ENCHANTMENT_TABLE",
    "ENDER_PORTAL",
    "PORTAL",
    "MOB_SPAWNER",
}

# Patterns
_IMPORT_NMS_RE = re.compile(r"^\s*import\s+(net\.minecraft\.server(?:\.[\w$]+)*)\s*;")
_IMPORT_CRAFTBUKKIT_VERSIONED_RE = re.compile(
    r"^\s*import\s+(org\.bukkit\.craftbukkit\.(v\d+_\d+_R\d+)(?:\.[\w$]+)*)\s*;"
)
_QUALIFIED_VERSIONED_NMS_RE = re.compile(r"\bnet\.minecraft\.server\.(v\d+_\d+_R\d+)\b")
_QUALIFIED_NMS_RE = re.compile(r"\bnet\.minecraft\.server\b")
_VERSION_SPLIT_RE = re.compile(r"\.getPackage\(\)\s*\.\s*getName\(\)\s*\.\s*split\s*\(")
_MATERIAL_RE = re.compile(r"\bMaterial\.([A-Z0-9_]+)\b")
_ITEMSTACK_DATA_RE = re.compile(
    r"\bnew\s+ItemStack\s*\([^;]*?,\s*(?:\([^)]+\)\s*)?\d+\s*(?:L|l)?\s*,\s*(?:\([^)]+\)\s*)?-?\d+\s*(?:L|l)?\s*\)"
)


def _iter_java_files(project_dir: Path) -> list[Path]:
    files = []
    for p in project_dir.rglob("*.java"):
        parts = {x.lower() for x in p.parts}
        if "target" in parts or "build" in parts or ".git" in parts or "expected_after" in parts:
            continue
        files.append(p)
    return sorted(files)


def _strip_comments_and_strings_preserve_lines(source: str) -> str:
    """Remove comments/strings but keep newlines so line numbers stay stable."""
    out: list[str] = []
    i = 0
    n = len(source)
    state = "normal"
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if state == "normal":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                out.append("  ")
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                out.append("  ")
                i += 2
                continue
            if ch == '"':
                state = "string"
                out.append('"')
                i += 1
                continue
            if ch == "'":
                state = "char"
                out.append("'")
                i += 1
                continue
            out.append(ch)
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                out.append("\n")
                state = "normal"
            else:
                out.append(" ")
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                out.append("  ")
                i += 2
                state = "normal"
            else:
                out.append("\n" if ch == "\n" else " ")
                i += 1
        elif state == "string":
            if ch == "\\":
                out.append(" ")
                if nxt == "\n":
                    out.append("\n")
                else:
                    out.append(" ")
                i += 2
                continue
            if ch == '"':
                out.append('"')
                state = "normal"
            else:
                out.append("\n" if ch == "\n" else " ")
            i += 1
        elif state == "char":
            if ch == "\\":
                out.append(" ")
                if nxt:
                    out.append(" " if nxt != "\n" else "\n")
                i += 2
                continue
            if ch == "'":
                out.append("'")
                state = "normal"
            else:
                out.append("\n" if ch == "\n" else " ")
            i += 1
    return "".join(out)


def _brace_balance_ok(source: str) -> bool:
    stripped = _strip_comments_and_strings_preserve_lines(source)
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    for ch in stripped:
        if ch in "({[":
            stack.append(ch)
        elif ch in ")}]":
            if not stack or stack[-1] != pairs[ch]:
                return False
            stack.pop()
    return not stack


def scan_java_source(source: str, file_path: str) -> list[Finding]:
    findings: list[Finding] = []
    if not _brace_balance_ok(source):
        findings.append(
            Finding(
                file=file_path,
                line=1,
                category="parse_error",
                severity="error",
                symbol="unbalanced-braces",
            )
        )
        # continue scanning anyway

    stripped = _strip_comments_and_strings_preserve_lines(source)
    lines = stripped.splitlines()
    raw_lines = source.splitlines()

    for idx, line in enumerate(lines, start=1):
        raw = raw_lines[idx - 1] if idx - 1 < len(raw_lines) else line

        m = _IMPORT_NMS_RE.search(raw)
        if m:
            symbol = m.group(1)
            # normalize to versioned package when present (e.g. net.minecraft.server.v1_12_R1)
            vm = re.search(r"(net\.minecraft\.server\.v\d+_\d+_R\d+)", symbol)
            if vm:
                symbol = vm.group(1)
            findings.append(Finding(file_path, idx, "server_internals", "error", symbol))

        m = _IMPORT_CRAFTBUKKIT_VERSIONED_RE.search(raw)
        if m:
            findings.append(Finding(file_path, idx, "server_internals", "error", m.group(1)))

        # qualified usages (avoid duplicating same line/import symbol)
        for qm in _QUALIFIED_VERSIONED_NMS_RE.finditer(raw):
            symbol = f"net.minecraft.server.{qm.group(1)}"
            f = Finding(file_path, idx, "server_internals", "error", symbol)
            if f not in findings:
                findings.append(f)

        # generic nms reference in code (not import already captured)
        if "net.minecraft.server" in raw and not _IMPORT_NMS_RE.search(raw):
            symbol_match = re.search(r"net\.minecraft\.server(?:\.[A-Za-z0-9_$.]+)?", raw)
            symbol = symbol_match.group(0) if symbol_match else "net.minecraft.server"
            f = Finding(file_path, idx, "server_internals", "error", symbol)
            if f not in findings:
                findings.append(f)

        if _VERSION_SPLIT_RE.search(line):
            findings.append(
                Finding(file_path, idx, "version_parsing", "warning", "split-version-package")
            )

        for mm in _MATERIAL_RE.finditer(line):
            name = mm.group(1)
            if name in _LEGACY_MATERIALS:
                findings.append(
                    Finding(file_path, idx, "legacy_material", "error", f"Material.{name}")
                )

        if _ITEMSTACK_DATA_RE.search(line):
            findings.append(
                Finding(file_path, idx, "legacy_item_data", "error", "ItemStack(data)")
            )

    # dedupe preserving order
    seen: set[Finding] = set()
    uniq: list[Finding] = []
    for f in findings:
        if f in seen:
            continue
        seen.add(f)
        uniq.append(f)
    return uniq


def scan_project(project_dir: str | Path) -> list[Finding]:
    root = Path(project_dir).resolve()
    findings: list[Finding] = []
    for path in _iter_java_files(root):
        rel = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001
            findings.append(
                Finding(rel, 1, "parse_error", "error", f"read-error:{exc.__class__.__name__}")
            )
            continue
        findings.extend(scan_java_source(source, rel))
    # stable sort
    findings.sort(key=lambda f: (f.file, f.line, f.category, f.symbol))
    return findings


def write_findings_json(
    project_dir: str | Path, findings: list[Finding], name: str = "findings.json"
) -> Path:
    root = Path(project_dir).resolve()
    out = root / name
    payload = {"findings": [f.to_dict() for f in findings]}
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
