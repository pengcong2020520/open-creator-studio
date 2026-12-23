"""Static AST security auditor enforcing the zero-crawler / zero-cookie red line."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

# Root module names and dotted prefixes strictly forbidden anywhere in the repo.
FORBIDDEN_IMPORT_ROOTS: frozenset[str] = frozenset(
    {
        "playwright",
        "selenium",
        "puppeteer",
        "pyppeteer",
        "scrapy",
        "requests",
        "httpx",
        "aiohttp",
        "urllib3",
        "yt_dlp",
        "youtube_dl",
        "curl_cffi",
        "mechanicalsoup",
        "robobrowser",
        "bs4",
        "beautifulsoup4",
        "browser_cookie3",
        "rookiepy",
        "ftplib",
        "socket",
        "ssl",
        "cookies",
        "curl",
        "wget",
    }
)

FORBIDDEN_IMPORT_PREFIXES: tuple[str, ...] = (
    "urllib.request",
    "http.client",
    "http.cookiejar",
    "http.cookies",
)

# Extra modules strictly forbidden inside src/ to prevent dynamic bypasses.
FORBIDDEN_SRC_IMPORT_ROOTS: frozenset[str] = frozenset(
    {
        "subprocess",
        "pty",
        "importlib",
        "ctypes",
        "webbrowser",
        "xmlrpc",
    }
)

FORBIDDEN_SRC_CALL_NAMES: frozenset[str] = frozenset(
    {
        "__import__",
        "eval",
        "exec",
        "compile",
    }
)

FORBIDDEN_OS_EXEC_EXACT: frozenset[str] = frozenset(
    {
        "system",
        "popen",
        "posix_spawn",
        "posix_spawnp",
    }
)

FORBIDDEN_SHELL_CMD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("curl_cli", re.compile(r"(?<![\w-])curl(?![\w-])")),
    ("wget_cli", re.compile(r"(?<![\w-])wget(?![\w-])")),
    ("yt_dlp_cli", re.compile(r"(?<![\w-])yt[-_]dlp(?![\w-])")),
    ("playwright_cli", re.compile(r"(?<![\w-])playwright(?![\w-])")),
    ("selenium_cli", re.compile(r"(?<![\w-])selenium(?![\w-])")),
    ("puppeteer_cli", re.compile(r"(?<![\w-])puppeteer(?![\w-])")),
    ("scrapy_cli", re.compile(r"(?<![\w-])scrapy(?![\w-])")),
)


def _is_forbidden_module(module_name: str) -> bool:
    if not module_name:
        return False
    root = module_name.split(".", 1)[0]
    if root in FORBIDDEN_IMPORT_ROOTS:
        return True
    for prefix in FORBIDDEN_IMPORT_PREFIXES:
        if module_name == prefix or module_name.startswith(prefix + "."):
            return True
    return False


def _is_forbidden_os_func(name: str) -> bool:
    return (
        name in FORBIDDEN_OS_EXEC_EXACT
        or name.startswith("exec")
        or name.startswith("spawn")
    )


def scan_python_source(source: str, filename: str = "<memory>", *, is_src: bool = True) -> list[dict[str, Any]]:
    """Inspect a single Python source string via AST and return violations."""
    violations: list[dict[str, Any]] = []
    tree = ast.parse(source, filename=filename)

    # Track aliases for `os` and `builtins` plus direct `from os import ...` bindings.
    os_aliases: set[str] = set()
    os_direct_funcs: dict[str, str] = {}
    builtins_aliases: set[str] = set()
    builtins_direct_funcs: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                bound = alias.asname or name.split(".", 1)[0]
                if _is_forbidden_module(name):
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_import",
                            "detail": f"Forbidden module imported: {name}",
                        }
                    )
                if is_src and name.split(".", 1)[0] in FORBIDDEN_SRC_IMPORT_ROOTS:
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_src_module",
                            "detail": f"src/ must not import {name}",
                        }
                    )
                if name == "os":
                    os_aliases.add(bound)
                elif name == "builtins":
                    builtins_aliases.add(bound)

        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".", 1)[0]
            if _is_forbidden_module(mod):
                violations.append(
                    {
                        "file": filename,
                        "line": node.lineno,
                        "rule": "forbidden_import_from",
                        "detail": f"Forbidden module imported from: {mod}",
                    }
                )
            if is_src and root_mod in FORBIDDEN_SRC_IMPORT_ROOTS:
                violations.append(
                    {
                        "file": filename,
                        "line": node.lineno,
                        "rule": "forbidden_src_module",
                        "detail": f"src/ must not import from {mod}",
                    }
                )
            for alias in node.names:
                combined = f"{mod}.{alias.name}" if mod else alias.name
                bound = alias.asname or alias.name
                if _is_forbidden_module(combined):
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_import_from_member",
                            "detail": f"Forbidden module member imported: {combined}",
                        }
                    )
                if is_src and mod == "os" and _is_forbidden_os_func(alias.name):
                    os_direct_funcs[bound] = alias.name
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_src_os_exec_import",
                            "detail": f"src/ must not import os.{alias.name}",
                        }
                    )
                if is_src and mod == "builtins" and alias.name in FORBIDDEN_SRC_CALL_NAMES:
                    builtins_direct_funcs[bound] = alias.name
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_src_dynamic_builtin_import",
                            "detail": f"src/ must not import builtins.{alias.name}",
                        }
                    )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func

        # Always catch __import__(...) and *.import_module(...) calls targeting forbidden modules
        is_dyn_import = (
            isinstance(func, ast.Name) and func.id == "__import__"
        ) or (
            isinstance(func, ast.Attribute) and func.attr == "import_module"
        )
        if is_dyn_import and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                if _is_forbidden_module(arg0.value):
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_dynamic_import",
                            "detail": f"Forbidden dynamic import: {arg0.value}",
                        }
                    )

        if not is_src:
            continue

        # In src/, unconditionally forbid __import__ / eval / exec / compile calls
        if isinstance(func, ast.Name):
            if func.id in FORBIDDEN_SRC_CALL_NAMES:
                violations.append(
                    {
                        "file": filename,
                        "line": node.lineno,
                        "rule": "forbidden_src_dynamic_call",
                        "detail": f"src/ must not call {func.id}()",
                    }
                )
            elif func.id in builtins_direct_funcs:
                violations.append(
                    {
                        "file": filename,
                        "line": node.lineno,
                        "rule": "forbidden_src_dynamic_call",
                        "detail": f"src/ must not call builtins.{builtins_direct_funcs[func.id]}()",
                    }
                )
            elif func.id in os_direct_funcs:
                violations.append(
                    {
                        "file": filename,
                        "line": node.lineno,
                        "rule": "forbidden_src_os_exec",
                        "detail": f"src/ must not call os.{os_direct_funcs[func.id]}()",
                    }
                )

        elif isinstance(func, ast.Attribute):
            # os.system / os.popen / os.exec* / os.spawn* / os.posix_spawn* (with alias support)
            if isinstance(func.value, ast.Name):
                if func.value.id in os_aliases and _is_forbidden_os_func(func.attr):
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_src_os_exec",
                            "detail": f"src/ must not call {func.value.id}.{func.attr}()",
                        }
                    )
                if func.value.id in builtins_aliases and func.attr in FORBIDDEN_SRC_CALL_NAMES:
                    violations.append(
                        {
                            "file": filename,
                            "line": node.lineno,
                            "rule": "forbidden_src_dynamic_call",
                            "detail": f"src/ must not call {func.value.id}.{func.attr}()",
                        }
                    )

    return violations


def scan_shell_file(path: Path) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    text = path.read_text(encoding="utf-8")
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        for rule_name, pattern in FORBIDDEN_SHELL_CMD_PATTERNS:
            if pattern.search(line):
                violations.append(
                    {
                        "file": str(path),
                        "line": lineno,
                        "rule": f"forbidden_shell_{rule_name}",
                        "detail": f"Forbidden crawler command reference: {line}",
                    }
                )
    return violations


def scan_directory(root: Path) -> dict[str, Any]:
    """Scan all Python and shell files under root for zero-crawler compliance."""
    root = root.resolve()
    violations: list[dict[str, Any]] = []
    py_count = 0
    sh_count = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {"__pycache__", ".git", ".backup"} or part.startswith(".backup_") for part in path.parts):
            continue
        rel = path.relative_to(root)
        if path.suffix == ".py":
            py_count += 1
            is_src = rel.parts[0] == "src" if rel.parts else False
            source = path.read_text(encoding="utf-8")
            violations.extend(scan_python_source(source, str(rel), is_src=is_src))
        elif path.suffix == ".sh":
            sh_count += 1
            violations.extend(scan_shell_file(path))

    return {
        "ok": len(violations) == 0,
        "root": str(root),
        "scanned_python_files": py_count,
        "scanned_shell_files": sh_count,
        "violation_count": len(violations),
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AST zero-crawler static security audit")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="Directory to scan")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args(argv)

    report = scan_directory(Path(args.root))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        print(
            f"[{status}] zero-crawler audit: "
            f"python={report['scanned_python_files']} shell={report['scanned_shell_files']} "
            f"violations={report['violation_count']}"
        )
        for item in report["violations"]:
            print(f"  - {item['file']}:{item['line']} [{item['rule']}] {item['detail']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
