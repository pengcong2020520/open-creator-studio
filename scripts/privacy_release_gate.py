#!/usr/bin/env python3
"""
Release-grade privacy, zero-real-person, zero-media, and zero-crawler gate.

This script contains ZERO personal names, accounts, or private identifiers
(neither plaintext nor encoded). Users can pass local private blocklist files
via --extra-blocklist-file (repeatable or comma-separated) before publishing.

Pure Python standard library + optional macOS Swift Vision face detector.
Exit code 0 = PASS, non-zero = FAIL.
"""
from __future__ import annotations

import argparse
import ast
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

FORBIDDEN_SUFFIXES: Set[str] = {
    # Video / Audio
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv",
    ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff",
    # Weights / ML artifacts
    ".pth", ".safetensors", ".ckpt", ".pt", ".bin",
    ".npy", ".npz", ".onnx", ".pkl", ".pickle",
    ".gguf", ".h5", ".hdf5", ".pb", ".tflite", ".mlpackage",
    # Archives
    ".zip", ".tar", ".gz", ".tgz", ".7z", ".rar",
    # Local databases
    ".sqlite", ".sqlite3", ".db",
    # Keys / Certificates
    ".pem", ".key", ".p12", ".pfx",
}

IMAGE_SUFFIXES: Set[str] = {
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".gif", ".avif",
}

TEXT_SUFFIXES: Set[str] = {
    ".py", ".sh", ".js", ".mjs", ".ts", ".tsx", ".json", ".jsonl",
    ".md", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".ipynb",
    ".html", ".css", ".svg", ".xml", ".csv",
}

PLAIN_TEXT_FILENAMES: Set[str] = {
    "LICENSE", "Makefile", "Dockerfile", ".gitignore", ".gitattributes",
    ".editorconfig", ".env.example", "Pipfile", "README", "CHANGELOG",
}

DEP_MANIFEST_NAMES: Set[str] = {
    "pyproject.toml", "package.json", "pipfile",
    "setup.py", "setup.cfg", "environment.yml", "environment.yaml",
}

SKIP_DIRS: Set[str] = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv", "venv", "node_modules",
}

ALLOWED_PRIVATE_PLACEHOLDERS: Set[str] = {".gitkeep", "README.md"}

# Generic open-source crawler / cookie-theft libraries (no personal identifiers).
_CRAWLER_TOKENS = [
    "cGxheXdyaWdodA==",
    "c2VsZW5pdW0=",
    "cHVwcGV0ZWVy",
    "c2NyYXB5",
    "eXRfZGxw",
    "eW91dHViZV9kbA==",
    "cHlwcGV0ZWVy",
    "dW5kZXRlY3RlZF9jaHJvbWVkcml2ZXI=",
    "bWVjaGFuaWNhbHNvdXA=",
    "cm9ib2Jyb3dzZXI=",
    "aW5zdGFsb2FkZXI=",
    "dHdlZXB5",
    "YnJvd3Nlcl9jb29raWUz",
    "cm9va2llcHk=",
    "cHljb29raWVjaGVhdA==",
    "Y3VybF9jZmZp",
    "ZHJpc3Npb25wYWdl",
    "Y2Ftb3Vmb3g=",
    "bm9kcml2ZXI=",
    "c2VsZW5pdW1iYXNl",
    "bWl0bXByb3h5",
]

# Generic CLI crawler tokens (regex patterns matched inside shell/subprocess calls).
_CRAWLER_CLI_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("yt-dlp", re.compile(r"(?<![A-Za-z0-9_])yt[-_]dlp(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("youtube-dl", re.compile(r"(?<![A-Za-z0-9_])youtube[-_]dl(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("playwright", re.compile(r"(?<![A-Za-z0-9_])playwright(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("selenium", re.compile(r"(?<![A-Za-z0-9_])selenium(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("scrapy", re.compile(r"(?<![A-Za-z0-9_])scrapy(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("puppeteer", re.compile(r"(?<![A-Za-z0-9_])puppeteer(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("mitmproxy", re.compile(r"(?<![A-Za-z0-9_])mitmproxy(?![A-Za-z0-9_])", re.IGNORECASE)),
]

# Generic OS home / root / mount path prefixes.
_PATH_TOKENS = [
    "L1VzZXJzLw==",
    "L2hvbWUv",
    "QzpcVXNlcnNc",
    "QzovVXNlcnMv",
    "L1ZvbHVtZXMv",
    "L3Jvb3Qv",
]

# Split literals avoid triggering self-scans on detector definitions.
_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("contact_email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("contact_phone", re.compile(r"(?<![A-Za-z0-9])1[3-9]\d{9}(?![A-Za-z0-9])")),
    ("openai_style_key", re.compile(r"\bsk" r"-[A-Za-z0-9_-]{20,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk" r"-ant-[A-Za-z0-9_-]{12,}\b")),
    ("huggingface_token", re.compile(r"\bhf" r"_[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAI" r"za[A-Za-z0-9_-]{30,}\b")),
    ("github_pat", re.compile(r"\b(?:gh" r"p_[A-Za-z0-9]{25,}|github" r"_pat_[A-Za-z0-9_]{30,})\b")),
    ("aws_access_key", re.compile(r"\bAK" r"IA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN " r"[A-Z0-9 ]*PRIVATE KEY-----")),
    ("platform_cookie_sessdata", re.compile(r"SESS" r"DATA\s*=", re.IGNORECASE)),
    ("platform_cookie_bilijct", re.compile(r"bili_" r"jct\s*=", re.IGNORECASE)),
    ("platform_cookie_dede", re.compile(r"Dede" r"UserID\s*=", re.IGNORECASE)),
    ("bilibili_bv_id", re.compile(r"\bBV" r"1[0-9A-Za-z]{9}\b")),
]

_SHELL_COOKIE_HEADER_RE = re.compile(r"(?:-H|--header)\s+['\"]?Coo" r"kie\s*:", re.IGNORECASE)
_SVG_DATA_IMAGE_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)
_KNOWN_BINARY_MAGIC: Tuple[bytes, ...] = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"RIFF",
    b"ID3",
    b"fLaC",
    b"OggS",
    b"PK\x03\x04",
    b"\x1f\x8b",
    b"SQLite format 3",
    b"GGUF",
    b"\x89HDF\r\n\x1a\n",
)

SWIFT_FACE_CHECK = r"""
import Foundation
import Vision
import ImageIO

let args = CommandLine.arguments
if args.count < 2 {
    print("[]")
    exit(0)
}

var results: [[String: Any]] = []
for path in args.dropFirst() {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cgImg = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        results.append(["path": path, "error": "unreadable_image", "face_count": -1])
        continue
    }
    let req = VNDetectFaceRectanglesRequest()
    let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
    do {
        try handler.perform([req])
        let count = req.results?.count ?? 0
        results.append(["path": path, "face_count": count])
    } catch {
        results.append(["path": path, "error": "\(error)", "face_count": -1])
    }
}

if let data = try? JSONSerialization.data(withJSONObject: results, options: []),
   let text = String(data: data, encoding: .utf8) {
    print(text)
} else {
    print("[]")
}
"""


def _decode_list(tokens: List[str]) -> List[str]:
    return [base64.b64decode(t.encode("ascii")).decode("utf-8") for t in tokens]


def _normalize_blocklist_files(extra_blocklist_files: Optional[List[str | Path]]) -> List[Path]:
    out: List[Path] = []
    if not extra_blocklist_files:
        return out
    for raw in extra_blocklist_files:
        parts = str(raw).split(",")
        for part in parts:
            s = part.strip()
            if s:
                out.append(Path(s))
    return out


def _load_extra_blocklist(files: List[Path]) -> Tuple[List[str], List[Dict[str, Any]]]:
    terms: List[str] = []
    seen: Set[str] = set()
    errors: List[Dict[str, Any]] = []
    for fp in files:
        p = fp.expanduser().resolve()
        if not p.exists() or not p.is_file():
            errors.append({
                "check": "blocklist_file_missing",
                "file": str(fp),
                "detail": "extra blocklist file not found",
            })
            continue
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except Exception as exc:
            errors.append({
                "check": "blocklist_file_error",
                "file": str(fp),
                "detail": str(exc),
            })
            continue
        for ln in lines:
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            low = s.lower()
            if low not in seen:
                seen.add(low)
                terms.append(s)
    return terms, errors


def _iter_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        dp = Path(dirpath)
        for fn in sorted(filenames):
            # Linked worktrees keep a root Git pointer instead of a directory.
            if dp == root and fn == ".git" and not (dp / fn).is_symlink():
                with (dp / fn).open("rb") as pointer:
                    if re.fullmatch(rb"gitdir: [^\r\n]+\r?\n?", pointer.read(8193)):
                        continue
            files.append(dp / fn)
    return files


def _is_inside_private(rel: Path) -> bool:
    return "private" in rel.parts


def _strip_ipython_magics(src: str) -> Tuple[str, List[Tuple[int, str]]]:
    py_lines: List[str] = []
    magics: List[Tuple[int, str]] = []
    for idx, ln in enumerate(src.splitlines(), start=1):
        stripped = ln.lstrip()
        if stripped.startswith(("!", "%")):
            magics.append((idx, stripped))
            py_lines.append("")
        else:
            py_lines.append(ln)
    return "\n".join(py_lines), magics


def _extract_string_literals(node: ast.AST) -> List[str]:
    found: List[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            found.append(sub.value)
    return found


def _check_ast_crawlers_source(src: str, rel_str: str, crawlers: Set[str], line_offset: int = 0) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(src, filename=rel_str)
    except SyntaxError as exc:
        return [{
            "check": "python_syntax",
            "file": rel_str,
            "line": (exc.lineno or 0) + line_offset,
            "detail": exc.msg,
        }]

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", 0) + line_offset
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0].lower()
                if root_mod in crawlers:
                    findings.append({
                        "check": "crawler_import",
                        "file": rel_str,
                        "line": lineno,
                        "detail": f"forbidden module import: {root_mod}",
                    })
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0].lower()
            if root_mod in crawlers:
                findings.append({
                    "check": "crawler_import",
                    "file": rel_str,
                    "line": lineno,
                    "detail": f"forbidden module import: {root_mod}",
                })
        elif isinstance(node, ast.Call):
            fn_name = ""
            owner_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
                if isinstance(node.func.value, ast.Name):
                    owner_name = node.func.value.id

            # Dynamic imports: __import__(...) or importlib.import_module(name=...)
            if fn_name in {"__import__", "import_module"}:
                candidates: List[ast.AST] = []
                if node.args:
                    candidates.append(node.args[0])
                for kw in node.keywords:
                    if kw.arg == "name":
                        candidates.append(kw.value)
                for cand in candidates:
                    if isinstance(cand, ast.Constant) and isinstance(cand.value, str):
                        root_mod = cand.value.split(".")[0].lower()
                        if root_mod in crawlers:
                            findings.append({
                                "check": "crawler_dynamic_import",
                                "file": rel_str,
                                "line": lineno,
                                "detail": f"forbidden dynamic import: {root_mod}",
                            })

            # Shell / subprocess crawler command invocations
            is_exec_call = (
                (owner_name == "subprocess" and fn_name in {"run", "Popen", "call", "check_call", "check_output"})
                or (owner_name == "os" and fn_name in {"system", "popen"})
            )
            if is_exec_call:
                str_args: List[str] = []
                for arg in node.args:
                    str_args.extend(_extract_string_literals(arg))
                for kw in node.keywords:
                    if kw.arg == "args":
                        str_args.extend(_extract_string_literals(kw.value))
                joined = " ".join(str_args)
                for cli_name, pat in _CRAWLER_CLI_PATTERNS:
                    if pat.search(joined):
                        findings.append({
                            "check": "crawler_subprocess",
                            "file": rel_str,
                            "line": lineno,
                            "detail": f"forbidden crawler command in subprocess/shell call: {cli_name}",
                        })
                        break
    return findings


def _check_shell_crawlers(content: str, rel_str: str) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    for idx, line in enumerate(content.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for cli_name, pat in _CRAWLER_CLI_PATTERNS:
            if pat.search(stripped):
                findings.append({
                    "check": "crawler_shell_cmd",
                    "file": rel_str,
                    "line": idx,
                    "detail": f"forbidden crawler command in shell script: {cli_name}",
                })
                break
        if _SHELL_COOKIE_HEADER_RE.search(stripped):
            findings.append({
                "check": "shell_cookie_header",
                "file": rel_str,
                "line": idx,
                "detail": "cookie-header request detected in shell script",
            })
    return findings


def _check_ipynb(fp: Path, rel_str: str, crawlers: Set[str]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    try:
        nb = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as exc:
        return [{"check": "ipynb_parse_error", "file": rel_str, "detail": str(exc)}]
    if not isinstance(nb, dict):
        return [{"check": "ipynb_invalid", "file": rel_str, "detail": "notebook root must be object"}]
    for c_idx, cell in enumerate(nb.get("cells", [])):
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        raw_src = cell.get("source", [])
        src = "".join(raw_src) if isinstance(raw_src, list) else str(raw_src)
        py_src, magics = _strip_ipython_magics(src)
        findings.extend(_check_ast_crawlers_source(py_src, f"{rel_str}#cell{c_idx}", crawlers))
        for m_line, m_text in magics:
            for cli_name, pat in _CRAWLER_CLI_PATTERNS:
                if pat.search(m_text):
                    findings.append({
                        "check": "crawler_notebook_magic",
                        "file": f"{rel_str}#cell{c_idx}",
                        "line": m_line,
                        "detail": f"forbidden crawler command in notebook magic: {cli_name}",
                    })
                    break
            if _SHELL_COOKIE_HEADER_RE.search(m_text):
                findings.append({
                    "check": "notebook_cookie_header",
                    "file": f"{rel_str}#cell{c_idx}",
                    "line": m_line,
                    "detail": "cookie-header request detected in notebook magic",
                })
    return findings


def _check_dependency_manifest(path: Path, rel_str: str, crawlers: Set[str]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    name = path.name.lower()
    is_dep = (
        (name.startswith("requirements") and name.endswith(".txt"))
        or name in DEP_MANIFEST_NAMES
    )
    if not is_dep:
        return findings
    text = path.read_text(encoding="utf-8", errors="ignore").lower()
    for mod in sorted(crawlers):
        pat = re.compile(rf"(?<![a-z0-9_]){re.escape(mod).replace('_', '[-_]')}(?![a-z0-9_])")
        if pat.search(text):
            findings.append({
                "check": "crawler_dependency",
                "file": rel_str,
                "detail": f"forbidden dependency declaration matching {mod}",
            })
    return findings


def _scan_text_block(
    content: str,
    rel_str: str,
    extra_terms: List[str],
    path_prefixes: List[str],
    check_prefix: str = "",
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    lower_content = content.lower()
    pfx = f"{check_prefix}_" if check_prefix else ""

    for term in extra_terms:
        if term.lower() in lower_content:
            findings.append({
                "check": f"{pfx}extra_blocklist_term",
                "file": rel_str,
                "detail": "matched entry from --extra-blocklist-file",
            })
            break

    for pref in path_prefixes:
        if pref in content:
            findings.append({
                "check": f"{pfx}local_home_path",
                "file": rel_str,
                "detail": f"matched absolute home/root path prefix: {pref}",
            })
            break

    for rule_name, pattern in _SECRET_PATTERNS:
        if pattern.search(content):
            findings.append({
                "check": f"{pfx}{rule_name}",
                "file": rel_str,
                "detail": f"matched pattern: {rule_name}",
            })
    return findings


def _extract_image_metadata_text(img_path: Path) -> str:
    """Pure-Python best-effort extraction of readable metadata strings from PNG/JPEG/etc."""
    chunks: List[str] = []
    try:
        data = img_path.read_bytes()
    except Exception:
        return ""

    # PNG tEXt / iTXt / zTXt chunks
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        pos = 8
        while pos + 8 <= len(data):
            length = int.from_bytes(data[pos:pos + 4], "big")
            ctype = data[pos + 4:pos + 8]
            body = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype in {b"tEXt", b"iTXt"}:
                chunks.append(body.decode("utf-8", errors="ignore"))
            elif ctype == b"zTXt":
                sep = body.find(b"\x00")
                if sep != -1 and sep + 2 <= len(body):
                    try:
                        chunks.append(zlib.decompress(body[sep + 2:]).decode("utf-8", errors="ignore"))
                    except Exception:
                        pass
            if ctype == b"IEND":
                break
    else:
        # Generic ASCII/UTF-8 metadata slices (EXIF / XMP / Comment)
        for m in re.finditer(rb"[\x20-\x7e]{6,}", data[:262144]):
            chunks.append(m.group(0).decode("ascii", errors="ignore"))

    return "\n".join(chunks)


def _is_binary_bytes(sample: bytes) -> bool:
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    for magic in _KNOWN_BINARY_MAGIC:
        if sample.startswith(magic):
            return True
    return False


def _check_vision_faces(images: List[Path], root: Path, strict: bool) -> Tuple[List[Dict[str, Any]], int, bool, str]:
    if not images:
        return [], 0, False, "not_needed"
    swift_bin = shutil.which("swift")
    if not swift_bin:
        msg = "swift binary unavailable for Vision face detection"
        if strict:
            return [{"check": "vision_unavailable", "file": ".", "detail": msg}], len(images), False, "unavailable"
        return [], len(images), False, "unavailable"

    with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=False, encoding="utf-8") as tf:
        tf.write(SWIFT_FACE_CHECK)
        script_path = Path(tf.name)
    try:
        cmd = [swift_bin, str(script_path)] + [str(p) for p in images]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()[:300]
            if strict:
                return [{"check": "vision_exec_error", "file": ".", "detail": detail}], len(images), False, "error"
            return [], len(images), False, "error"
        payload = json.loads(proc.stdout.strip() or "[]")
    except Exception as exc:
        if strict:
            return [{"check": "vision_exec_error", "file": ".", "detail": str(exc)}], len(images), False, "error"
        return [], len(images), False, "error"
    finally:
        script_path.unlink(missing_ok=True)

    findings: List[Dict[str, Any]] = []
    for item in payload:
        p = Path(item.get("path", ""))
        rel_str = str(p.relative_to(root)) if p.exists() and root in p.parents else str(p)
        face_count = int(item.get("face_count", -1))
        if face_count < 0:
            findings.append({
                "check": "vision_image_error",
                "file": rel_str,
                "detail": str(item.get("error", "decode_error")),
            })
        elif face_count > 0:
            findings.append({
                "check": "face_detected",
                "file": rel_str,
                "detail": f"face_count={face_count} (must be 0)",
            })
    status = "passed" if not findings else "failed"
    return findings, len(images), True, status


def run_gate(
    root: Path,
    strict: bool = True,
    skip_vision: bool = False,
    extra_blocklist_files: Optional[List[str | Path]] = None,
) -> Dict[str, Any]:
    root = root.resolve()
    if not root.exists():
        return {
            "ok": False,
            "root": str(root),
            "violations": [{"check": "root_missing", "file": str(root), "detail": "directory does not exist"}],
            "summary": {
                "files_scanned": 0,
                "images_scanned": 0,
                "vision_checked": False,
                "vision_status": "not_needed",
                "violation_count": 1,
            },
        }

    bl_paths = _normalize_blocklist_files(extra_blocklist_files)
    extra_terms, bl_errors = _load_extra_blocklist(bl_paths)
    crawlers = {c.lower() for c in _decode_list(_CRAWLER_TOKENS)}
    path_prefixes = _decode_list(_PATH_TOKENS)

    files = _iter_files(root)
    violations: List[Dict[str, Any]] = list(bl_errors)
    images: List[Path] = []
    py_count = 0
    text_count = 0

    for fp in files:
        rel = fp.relative_to(root)
        rel_str = rel.as_posix()
        name = fp.name
        suf = fp.suffix.lower()

        # Check relative path / filename against extra blocklist (case-insensitive)
        lower_rel = rel_str.lower()
        for term in extra_terms:
            if term.lower() in lower_rel:
                violations.append({
                    "check": "extra_blocklist_path",
                    "file": rel_str,
                    "detail": "relative path/filename matched entry from --extra-blocklist-file",
                })
                break

        # 1. Private directory leak guard (still scan allowed private/README.md text!)
        if _is_inside_private(rel):
            if name not in ALLOWED_PRIVATE_PLACEHOLDERS:
                violations.append({
                    "check": "private_dir_content",
                    "file": rel_str,
                    "detail": "non-placeholder file found inside private/",
                })
                continue
            if name == "README.md":
                text_count += 1
                try:
                    content = fp.read_text(encoding="utf-8")
                    violations.extend(_scan_text_block(content, rel_str, extra_terms, path_prefixes))
                except UnicodeDecodeError:
                    violations.append({
                        "check": "binary_in_text_file",
                        "file": rel_str,
                        "detail": "non-UTF8 content in private/README.md",
                    })
            continue

        # 2. Dotenv guard
        if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            violations.append({
                "check": "dotenv_file",
                "file": rel_str,
                "detail": "environment secret file must not be committed",
            })
            continue

        # 3. Forbidden media / weight / archive / key / db suffix guard
        if suf in FORBIDDEN_SUFFIXES:
            violations.append({
                "check": "forbidden_suffix",
                "file": rel_str,
                "detail": f"forbidden asset suffix: {suf}",
            })
            continue

        # 4. Image metadata + Vision face detection queue
        if suf in IMAGE_SUFFIXES:
            images.append(fp)
            meta_text = _extract_image_metadata_text(fp)
            if meta_text:
                violations.extend(_scan_text_block(meta_text, rel_str, extra_terms, path_prefixes, check_prefix="image_meta"))
            continue

        # 5. Python AST zero-crawler check
        if suf == ".py":
            py_count += 1
            try:
                py_src = fp.read_text(encoding="utf-8")
                violations.extend(_check_ast_crawlers_source(py_src, rel_str, crawlers))
            except UnicodeDecodeError:
                violations.append({"check": "binary_in_text_file", "file": rel_str, "detail": "non-UTF8 Python file"})
                continue

        # 6. Jupyter notebook AST + magic check
        if suf == ".ipynb":
            violations.extend(_check_ipynb(fp, rel_str, crawlers))

        # 7. Dependency manifest zero-crawler check
        violations.extend(_check_dependency_manifest(fp, rel_str, crawlers))

        # 8. Text vs unknown/extensionless binary inspection
        is_known_text = (suf in TEXT_SUFFIXES or name in PLAIN_TEXT_FILENAMES)
        if is_known_text:
            text_count += 1
            try:
                content = fp.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                violations.append({
                    "check": "binary_in_text_file",
                    "file": rel_str,
                    "detail": "non-UTF8 content in text file",
                })
                continue

            if suf == ".json":
                # Escaped characters in JSON strings must not obscure contact details.
                try:
                    decoded = json.dumps(json.loads(content), ensure_ascii=False)
                except (ValueError, RecursionError):
                    pass  # Schema validation handles malformed input separately.
                else:
                    content += "\n" + decoded
            if suf == ".sh":
                violations.extend(_check_shell_crawlers(content, rel_str))
            if suf == ".svg" and _SVG_DATA_IMAGE_RE.search(content):
                violations.append({
                    "check": "svg_embedded_image",
                    "file": rel_str,
                    "detail": "SVG contains embedded data:image/ base64 payload",
                })
            violations.extend(_scan_text_block(content, rel_str, extra_terms, path_prefixes))
        else:
            # Unknown or extensionless file: inspect first 8192 bytes
            try:
                with fp.open("rb") as bf:
                    sample = bf.read(8192)
            except Exception as exc:
                violations.append({"check": "file_read_error", "file": rel_str, "detail": str(exc)})
                continue
            if _is_binary_bytes(sample):
                violations.append({
                    "check": "unknown_binary_file",
                    "file": rel_str,
                    "detail": "binary magic or NUL byte detected in unrecognized/extensionless file",
                })
            else:
                try:
                    content = fp.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    violations.append({
                        "check": "unknown_binary_file",
                        "file": rel_str,
                        "detail": "non-UTF8 bytes detected in unrecognized/extensionless file",
                    })
                    continue
                text_count += 1
                violations.extend(_scan_text_block(content, rel_str, extra_terms, path_prefixes))

    if skip_vision and not strict:
        vision_findings: List[Dict[str, Any]] = []
        images_scanned = len(images)
        vision_checked = False
        vision_status = "skipped"
    else:
        vision_findings, images_scanned, vision_checked, vision_status = _check_vision_faces(
            images, root, strict=strict
        )
        violations.extend(vision_findings)

    return {
        "ok": len(violations) == 0,
        "root": str(root),
        "strict": strict,
        "extra_blocklist_terms_loaded": len(extra_terms),
        "summary": {
            "files_scanned": len(files),
            "python_files_ast_checked": py_count,
            "text_files_scanned": text_count,
            "images_scanned": images_scanned,
            "vision_checked": vision_checked,
            "vision_status": vision_status,
            "violation_count": len(violations),
        },
        "violations": violations,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-real-person, zero-media, zero-privacy, and zero-crawler release gate."
    )
    parser.add_argument("--root", default=".", help="Directory to scan (default: current directory)")
    parser.add_argument("--strict", action="store_true", help="Fail if Vision check cannot run on images")
    parser.add_argument("--skip-vision", action="store_true", help="Skip Vision check when not using --strict")
    parser.add_argument(
        "--extra-blocklist-file",
        action="append",
        default=[],
        help="Path to a local newline-delimited blocklist file (repeatable or comma-separated; ignores blank lines and # comments)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)

    report = run_gate(
        Path(args.root),
        strict=args.strict,
        skip_vision=args.skip_vision,
        extra_blocklist_files=args.extra_blocklist_file,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["summary"]
        status = "PASS" if report["ok"] else "FAIL"
        print(
            f"[privacy_release_gate] {status} | files={s['files_scanned']} "
            f"py_ast={s['python_files_ast_checked']} text={s['text_files_scanned']} "
            f"images={s['images_scanned']} vision={s['vision_status']} "
            f"violations={s['violation_count']}"
        )
        for v in report["violations"]:
            loc = f"{v['file']}:{v['line']}" if v.get("line") else v["file"]
            print(f"  - [{v['check']}] {loc}: {v['detail']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
