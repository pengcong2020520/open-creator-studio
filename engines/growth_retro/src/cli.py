"""Unified CLI entrypoint for creator-growth-retro."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .constants import PROJECT_ROOT
from .diagnose import render_diagnosis_markdown, run_diagnose
from .evolve import run_evolve
from .guide import build_guide, parse_platforms_arg
from .ingest import ingest_metrics
from .patcher import apply_patch
from .security_lint import scan_directory


def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="retro.sh",
        description="creator-growth-retro: 0 爬虫 BYOD 线上数据复盘、5 环节归因、自循环路谱与个人风格演进 CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # guide
    p_guide = sub.add_parser("guide", help="输出各平台 BYOD 截图/CSV/粘贴收数指南")
    p_guide.add_argument("--platforms", default="all", help="逗号分隔平台列表（bilibili,douyin,xiaohongshu,wechat_channels,youtube 或 all）")
    p_guide.add_argument("--format", dest="fmt", choices=["md", "json"], default="md", help="输出格式")

    # ingest
    p_ingest = sub.add_parser("ingest", help="吃入 BYOD JSON/CSV 快照并计算 delta_since_prev")
    p_ingest.add_argument("--data_dir", default=None, help="数据中枢目录（输出 snapshots/ 与 latest/summary.json）")
    p_ingest.add_argument("--profile", default=None, help="可选 creator-profile 根目录（默认数据目录为 <profile>/private/analytics）")
    p_ingest.add_argument("--input", required=True, help="输入文件（标准快照 JSON / 扁平 JSON / CSV / TSV）")
    p_ingest.add_argument("--capture_id", default=None, help="可选快照 ID")
    p_ingest.add_argument("--captured_at", default=None, help="可选 ISO 时间戳")
    p_ingest.add_argument("--collector", default=None, help="数据来源标记（默认 byod-user-provided）")
    p_ingest.add_argument("--merge_mode", choices=["upsert", "replace"], default="upsert", help="增量合并或全量替换")

    # diagnose
    p_diag = sub.add_parser("diagnose", help="执行 5 环节定量归因与跨平台分诊矩阵")
    p_diag.add_argument("--data_dir", default=None, help="数据中枢目录（读取 latest/summary.json）")
    p_diag.add_argument("--profile", default=None, help="可选 creator-profile 根目录（自动读取 public/ 并默认 <profile>/private/analytics）")
    p_diag.add_argument("--snapshot_path", default=None, help="可选直接指定只读快照 JSON 路径")
    p_diag.add_argument("--work_key", default=None, help="可选仅诊断指定 work_key")
    p_diag.add_argument("--profile_dir", default=None, help="可选 creator-profile/public/ 目录（读取可配置阈值/热词）")
    p_diag.add_argument("--required_keywords", default=None, help="可选逗号分隔必填赛道热词（如 AI,工作流）")
    p_diag.add_argument("--thresholds_json", default=None, help="可选自定义诊断阈值 JSON 文件")
    p_diag.add_argument("--out_json", default=None, help="输出 diagnosis.json 路径")
    p_diag.add_argument("--out_md", default=None, help="输出 diagnosis.md 路径")

    # evolve
    p_evolve = sub.add_parser("evolve", help="生成/增量更新 growth_roadmap.md 与 profile_patch.json")
    p_evolve.add_argument("--diagnosis", required=True, help="diagnosis.json 路径")
    p_evolve.add_argument("--out_dir", required=True, help="产物输出目录")
    p_evolve.add_argument("--profile", default=None, help="可选 creator-profile 根目录（自动读取 public/ 与历史 growth_roadmap.md）")
    p_evolve.add_argument("--profile_dir", default=None, help="可选现有 creator-profile/public/ 目录（填充 before）")
    p_evolve.add_argument("--roadmap_path", default=None, help="可选已有 growth_roadmap.md 只读历史路径（仅读取旧日志，新版只输出到 out_dir 并生成补丁）")
    p_evolve.add_argument("--script_draft", default=None, help="可选口播 AI 初稿路径")
    p_evolve.add_argument("--script_final", default=None, help="可选创作者亲改口播终稿路径")

    # apply-patch
    p_patch = sub.add_parser("apply-patch", help="安全预览或经确认回写 profile_patch.json 至 public/")
    p_patch.add_argument("--patch", required=True, help="profile_patch.json 路径")
    p_patch.add_argument("--profile", default=None, help="可选 creator-profile 根目录（自动映射至 <profile>/public）")
    p_patch.add_argument("--profile_dir", default=None, help="目标 creator-profile/public/ 目录（硬禁 private/）")
    p_patch.add_argument("--dry_run", action="store_true", help="仅预览 unified diff，不落盘")
    p_patch.add_argument("--confirm", action="store_true", help="创作者已确认，自动备份后正式写入")
    p_patch.add_argument("--only_ids", default=None, help="可选逗号分隔补丁条目 ID（如 C01,C03）")

    # security-check
    p_sec = sub.add_parser("security-check", help="运行代码级零爬虫 AST 静态审计")
    p_sec.add_argument("--root", default=str(PROJECT_ROOT), help="待扫描根目录")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "guide":
            platforms = parse_platforms_arg(args.platforms)
            out = build_guide(platforms, fmt=args.fmt)
            if isinstance(out, dict):
                _print_json(out)
            else:
                print(out, end="")
            return 0

        if args.command == "ingest":
            resolved_data_dir = (
                Path(args.data_dir)
                if args.data_dir
                else (Path(args.profile) / "private" / "analytics" if args.profile else None)
            )
            if resolved_data_dir is None:
                raise ValueError("Provide either --data_dir or --profile.")
            res = ingest_metrics(
                resolved_data_dir,
                Path(args.input),
                capture_id=args.capture_id,
                captured_at=args.captured_at,
                collector=args.collector,
                merge_mode=args.merge_mode,
            )
            _print_json(res)
            return 0

        if args.command == "diagnose":
            resolved_profile_pub = (
                Path(args.profile_dir)
                if args.profile_dir
                else (Path(args.profile) / "public" if args.profile else None)
            )
            resolved_data_dir = (
                Path(args.data_dir)
                if args.data_dir
                else (
                    Path(args.profile) / "private" / "analytics"
                    if (args.profile and not args.snapshot_path)
                    else None
                )
            )
            req_kws = (
                [k.strip() for k in args.required_keywords.split(",") if k.strip()]
                if args.required_keywords is not None
                else None
            )
            thresholds_override = (
                json.loads(Path(args.thresholds_json).read_text(encoding="utf-8"))
                if args.thresholds_json
                else None
            )
            diag = run_diagnose(
                resolved_data_dir,
                snapshot_path=Path(args.snapshot_path) if args.snapshot_path else None,
                work_key=args.work_key,
                required_keywords=req_kws,
                thresholds_override=thresholds_override,
                profile_dir=resolved_profile_pub,
                out_json=Path(args.out_json) if args.out_json else None,
                out_md=Path(args.out_md) if args.out_md else None,
            )
            if args.out_json or args.out_md:
                _print_json(
                    {
                        "ok": True,
                        "source_capture_id": diag.get("source_capture_id"),
                        "summary": diag["summary"],
                        "out_json": args.out_json,
                        "out_md": args.out_md,
                    }
                )
            else:
                print(render_diagnosis_markdown(diag), end="")
            return 0

        if args.command == "evolve":
            resolved_profile_pub = (
                Path(args.profile_dir)
                if args.profile_dir
                else (Path(args.profile) / "public" if args.profile else None)
            )
            resolved_roadmap = Path(args.roadmap_path) if args.roadmap_path else None
            if resolved_roadmap is None and resolved_profile_pub is not None:
                cand_rm = resolved_profile_pub / "growth_roadmap.md"
                if cand_rm.exists():
                    resolved_roadmap = cand_rm
            res = run_evolve(
                Path(args.diagnosis),
                Path(args.out_dir),
                profile_dir=resolved_profile_pub,
                roadmap_path=resolved_roadmap,
                script_draft=Path(args.script_draft) if args.script_draft else None,
                script_final=Path(args.script_final) if args.script_final else None,
            )
            _print_json(res)
            return 0

        if args.command == "apply-patch":
            resolved_profile_pub = (
                Path(args.profile_dir)
                if args.profile_dir
                else (Path(args.profile) / "public" if args.profile else None)
            )
            if resolved_profile_pub is None:
                raise ValueError("Provide either --profile_dir or --profile.")
            only_ids = (
                [x.strip() for x in args.only_ids.split(",") if x.strip()]
                if args.only_ids
                else None
            )
            res = apply_patch(
                Path(args.patch),
                resolved_profile_pub,
                dry_run=args.dry_run,
                confirm=args.confirm,
                selected_ids=only_ids,
            )
            _print_json(res)
            return 0

        if args.command == "security-check":
            report = scan_directory(Path(args.root))
            _print_json(report)
            return 0 if report["ok"] else 1

    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
