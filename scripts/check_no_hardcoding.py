#!/usr/bin/env python3
"""Permanent CI anti-hardcoding gate for open-creator-studio (pure stdlib).

Rules are loaded from scripts/config/no_hardcoding_rules.json so the gate itself
contains zero hardcoded model names, platform branches, hex colors, or episode text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "config" / "no_hardcoding_rules.json"


def load_rules(rules_path: Path = DEFAULT_RULES_PATH) -> Dict[str, Any]:
    return json.loads(rules_path.read_text(encoding="utf-8"))


def _is_under_engine_src(rel_parts: tuple[str, ...]) -> bool:
    if rel_parts[:2] == ("engines", "workbench"):
        return True
    return (
        len(rel_parts) >= 4
        and rel_parts[0] == "engines"
        and rel_parts[2] == "src"
    )


def _is_schema_or_community_json(rel_parts: tuple[str, ...], suffix: str) -> bool:
    if suffix != ".json":
        return False
    if len(rel_parts) >= 2 and rel_parts[0] == "spec":
        return True
    if len(rel_parts) >= 2 and rel_parts[0] == "community-profiles":
        return True
    return False


def scan_repository(
    root: Path = DEFAULT_ROOT,
    *,
    rules_path: Path = DEFAULT_RULES_PATH,
) -> Dict[str, Any]:
    root = root.resolve()
    rules = load_rules(rules_path)
    skip_dirs = set(rules.get("skip_dirs") or [])
    config_exempt = set(rules.get("config_exempt_dirs") or [])
    theme_markers = tuple(rules.get("theme_contract_markers") or ())

    model_re = re.compile("|".join(rules.get("model_codename_patterns") or []), re.IGNORECASE)
    plat_branch_re = re.compile("|".join(rules.get("platform_branch_patterns") or []))
    single_ep_re = re.compile("|".join(re.escape(s) for s in (rules.get("single_episode_literals") or [])))
    deprecated_keys = list(rules.get("deprecated_schema_keys") or [])
    for parts in (rules.get("deprecated_schema_key_parts") or []):
        if isinstance(parts, list) and parts:
            deprecated_keys.append("".join(str(p) for p in parts))
    deprecated_re = re.compile(
        r"\b(?:" + "|".join(re.escape(k) for k in deprecated_keys) + r")\b"
    ) if deprecated_keys else re.compile(r"(?!)")
    hex_re = re.compile(str(rules.get("hex_color_regex") or r"(?<![0-9A-Fa-f])#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])"))
    local_home_re = re.compile(str(rules.get("local_home_path_regex") or r"(?!)"))

    violations: List[Dict[str, Any]] = []
    scanned_files = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        rel_parts = rel.parts
        if any(part in skip_dirs for part in rel_parts[:-1]):
            continue
        if any(part in config_exempt for part in rel_parts[:-1]) and not _is_schema_or_community_json(rel_parts, path.suffix.lower()):
            continue

        suffix = path.suffix.lower()
        in_engine_src = _is_under_engine_src(rel_parts) and suffix == ".py"
        in_schema_or_comm = _is_schema_or_community_json(rel_parts, suffix)
        # User-facing pages, documentation and tests must not ship machine-local
        # paths, obsolete schema fields or model codenames either. CSS palettes
        # and negative test fixtures are not engine policy branches.
        extra = suffix in (".js", ".css", ".md", ".py", ".sh", ".html", ".yml", ".yaml") or rel_parts == ("scripts", "ocs")
        if not (in_engine_src or in_schema_or_comm or extra):
            continue

        scanned_files += 1
        text = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()

            m = model_re.search(line)
            if m:
                violations.append({
                    "rule": "E_MODEL_CODENAME",
                    "file": str(rel),
                    "line": lineno,
                    "match": m.group(0),
                    "snippet": stripped[:140],
                })

            m = deprecated_re.search(line)
            if m:
                violations.append({
                    "rule": "E_DEPRECATED_SCHEMA_KEY",
                    "file": str(rel),
                    "line": lineno,
                    "match": m.group(0),
                    "snippet": stripped[:140],
                })

            m = local_home_re.search(line)
            if m:
                violations.append({
                    "rule": "E_LOCAL_HOME_PATH",
                    "file": str(rel),
                    "line": lineno,
                    "match": m.group(0),
                    "snippet": stripped[:140],
                })

            if in_engine_src:
                m = plat_branch_re.search(line)
                if m:
                    violations.append({
                        "rule": "E_PLATFORM_BRANCH",
                        "file": str(rel),
                        "line": lineno,
                        "match": m.group(0),
                        "snippet": stripped[:140],
                    })

                m = single_ep_re.search(line)
                if m:
                    violations.append({
                        "rule": "E_SINGLE_EPISODE_LITERAL",
                        "file": str(rel),
                        "line": lineno,
                        "match": m.group(0),
                        "snippet": stripped[:140],
                    })

                if not any(tok in line for tok in theme_markers):
                    m = hex_re.search(line)
                    if m:
                        violations.append({
                            "rule": "E_HARDCODED_HEX_COLOR",
                            "file": str(rel),
                            "line": lineno,
                            "match": m.group(0),
                            "snippet": stripped[:140],
                        })

    by_rule: Dict[str, int] = {}
    for v in violations:
        by_rule[v["rule"]] = by_rule.get(v["rule"], 0) + 1

    return {
        "ok": len(violations) == 0,
        "root": str(root),
        "scanned_files": scanned_files,
        "violation_count": len(violations),
        "by_rule": by_rule,
        "violations": violations,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anti-hardcoding CI gate for open-creator-studio")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="Repository root to scan")
    parser.add_argument("--rules", default=str(DEFAULT_RULES_PATH), help="Path to rules JSON")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args(argv)

    report = scan_repository(Path(args.root), rules_path=Path(args.rules))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        print(
            f"[{status}] anti-hardcoding gate: scanned={report['scanned_files']} "
            f"violations={report['violation_count']}"
        )
        for v in report["violations"]:
            print(f"  - {v['file']}:{v['line']} [{v['rule']}] {v['match']} | {v['snippet']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
