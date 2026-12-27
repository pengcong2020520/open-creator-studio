"""Local agent entry point for single-platform screen edits."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

from engines.profile_coach.src.transactions import directory_lock
from . import (VERSION, assets, casting, direction, edit, gallery, gallery_links, handoff, insights, learning,
               library, profile, storage, story, techniques, voice)


ROUTES = {
    "discuss": ([], "discussion"),
    "status": (["status"], "status"),
    "text": (["script_style lint"], "text"),
    "assets": (["scan"], "asset_index"),
    "brief": (["brief"], "source_check"),
    "compose": (["compose"], "proposal"),
    "shot": (["shot"], "edit_list"),
    "dub": (["voice sentence"], "audition"),
    "portrait": (["voice check", "voice portrait"], "clip_review"),
    "repair": (["repair"], "pending_review"),
    "choice": (["decide"], "episode_decision"),
    "profile": (["profile read"], "scoped_preferences"),
    "picture": (["plan"], "edit_list"),
    "preview": (["plan", "preview"], "preview"),
    "final": (["plan", "confirm", "final"], "pending_review"),
    "review": (["review"], "review_record"),
    "package": (["package"], "handoff"),
    "pronunciation": ([], "pronunciation_advice"),
    "retro": ([], "analysis_only"),
    "topic": (["insights topic"], "author_decision"),
    "technique": (["techniques list"], "method"),
    "library": (["library list"], "references"),
    "gallery": (["gallery build"], "offline_pages"),
    "learning": ([], "discussion"),
}


def route(intent: str, locked: bool, located: bool):
    steps, stop = ROUTES[intent]
    if intent in ("text", "compose") and locked:
        steps, stop = [], "locked_script"
    if intent in ("picture", "preview", "final") and not located:
        steps = ["scan"] + steps
    result = {"steps": steps, "stop": stop, "writes": [], "locked_script": locked}
    ownership = {
        "creator-materials": ("brief", "assets", "library", "gallery"),
        "creator-video-director": ("text", "compose"),
        "creator-voice-tts": ("pronunciation", "dub"),
        "creator-digital-human": ("portrait",),
        "creator-video-editing": ("technique", "picture", "shot", "repair", "preview", "final", "package"),
        "creator-insights": ("topic", "retro"),
        "creator-qa-reviewer": ("review",),
        "creator-profile-coach": ("profile", "choice"),
    }
    result["skill"] = next((k for k, intents in ownership.items() if intent in intents), None)
    if intent in ("brief", "shot", "dub", "portrait", "repair"):
        result["permission"] = {"check_before": steps[0], "auto_grant": False, "on_missing": "stop"}
    if intent == "dub":
        result.update(scope="confirmed_line", execution="one_sentence",
                      requires=["voice_approval", "voice_permission"],
                      skipped=["video_editing", "final", "package"])
    if intent == "portrait":
        result.update(scope="confirmed_line", requires=["edit_approval", "voice_approval", "voice_permission",
                                                      "portrait_permission", "audio_version"])
    if intent in ("picture", "preview", "final", "review", "package"):
        result["permission"] = {"check_before": steps[-1] if intent in ("review", "package") else "plan",
                                "requires": ["preview", "final"] if intent in ("picture", "preview") else ["final"],
                                "on_missing": "stop", "register": "grant", "auto_grant": False}
    if intent in ("pronunciation", "retro", "topic", "learning"):
        result["skipped"] = (["voice_synthesis", "video_editing"] if intent == "pronunciation"
                             else ["ingest", "create", "apply_patch"])
        if intent in ("retro", "topic"):
            result["entry"] = "insights " + intent
            result["skipped"] = ["ingest", "create", "apply_patch", "learn"]
        if intent == "learning":
            result["skipped"] = ["scan", "download", "experiment", "schedule", "profile"]
        result["scope"] = "consultation_only"
    return result


def parser():
    p = argparse.ArgumentParser(description="工作台 · 本地编排与单平台剪辑。命令返回 JSON。")
    p.add_argument("--version", action="version", version=f"Open Creator Studio {VERSION}")
    commands = p.add_subparsers(dest="action", required=True)

    def command(action, help_text, *, project=True, write=False):
        cmd = commands.add_parser(action, help=help_text)
        cmd.add_argument("--root", type=Path, required=True, help="仓库外的工作台目录")
        if project:
            cmd.add_argument("--id", required=True, help="项目编号")
        if write:
            cmd.add_argument("--base", required=True, help="上次读取返回的修订指纹")
        return cmd

    commands.add_parser("doctor", help="检查媒体工具，不安装软件")
    gallery.configure(commands.add_parser("gallery", help="浏览工作台分库和导入收藏"), indexed=True)
    insights.configure(commands.add_parser("insights", help="独立选题、只读复盘和显式存档"))
    techniques.configure(commands.add_parser("techniques", help="按意图或名称查技法，按需对照自制练习"))
    learning.configure(commands.add_parser("learn", help="按独立授权做一次受控观察或试剪"))
    library.configure(commands.add_parser("library", help="按分区关联与检查素材引用"))
    profile.configure(commands.add_parser("profile", help="按场景查询、维护和迁移个人档案"))
    r = commands.add_parser("route", help="按意图返回最少动作，仅读参数")
    r.add_argument("intent", choices=ROUTES)
    r.add_argument("--locked", action="store_true")
    r.add_argument("--located", action="store_true", help="已有素材及准确的时间点")
    command("init", "初始化或补齐中文目录", project=False)
    new = command("create", "创建一期", project=False)
    new.add_argument("--title", required=True)
    new.add_argument("--platform", required=True)
    new.add_argument("--series", default="独立项目")
    new.add_argument("--previous")
    command("identify", "从本期所在文件夹找回编号", project=False).add_argument("--directory", required=True)
    command("resume", "恢复中断的保存，不覆盖后续手改")
    command("overview", "为旧项目另存中文概览", write=True)
    state = command("status", "查看当前修订和交付状态")
    state.add_argument("--reference", help="另查一条经明确确认的个人参考")
    state.add_argument("--line", help="仅核验所选句的当前声像版本")
    decision = command("decide", "只保存、修改或撤回本期的选择", write=True)
    group = decision.add_mutually_exclusive_group(required=True)
    group.add_argument("--rule", help="本期选择 JSON，包含 topic、scope 和 value")
    group.add_argument("--withdraw", help="本期选择的 sha256")
    decision.add_argument("--confirm", help="作者核对差异后传回本次确认指纹")
    decision.add_argument("--dependency", action="append", default=[], help="另行获准核验的档案相对依赖")
    title = command("title", "修改标题并保留项目编号", write=True)
    title.add_argument("--title", required=True)
    for key, help_text in [("restore", "从快照产生新修订"), ("recover", "从快照另存恢复副本")]:
        cmd = command(key, help_text, write=key == "restore")
        cmd.add_argument("--snapshot", required=True)
    scan = command("scan", "只刷新所选素材分区")
    scan.add_argument("--category", choices=storage.MEDIA, default="video")
    auth = command("grant", "按本期许可登记指定分区的素材来源和用途")
    auth.add_argument("--category", choices=storage.MEDIA, default="video")
    auth.add_argument("--asset", required=True)
    auth.add_argument("--catalog", required=True)
    auth.add_argument("--kind", choices=assets.KINDS, required=True)
    auth.add_argument("--use", choices=("preview", "final", "revoked"), required=True)
    auth.add_argument("--permit", required=True, help="本地许可记录编号")
    auth.add_argument("--proof", type=json.loads, default=[], help="核实过的操作区间，毫秒")
    auth.add_argument("--conditions", type=json.loads, help="核对过的对照条件，含 input、setup、sound 和 mask")
    brief = command("brief", "按版本检查获准素材，可质疑对照条件")
    brief.add_argument("--category", choices=storage.MEDIA, default="video")
    brief.add_argument("--assets", nargs="+", required=True)
    brief.add_argument("--blind", action="store_true")
    compose = command("compose", "从标准输入接收本地 Agent 或作者的编排 JSON", write=True)
    compose.add_argument("--check", action="store_true", help="只看差异、缺口和待决定事项")
    compose.add_argument("--adopt", help="采用核对过的手改稿，传 status 返回的手改指纹")
    compose.add_argument("--accept", help="作者选择替换本版后传回 decision.accept")
    compose.add_argument("--scene", help="只查询此场景的偏好，省略则不读个人档案")
    compose.add_argument("--topic", help="指定场景时选取的主题")
    compose.add_argument("--context", action="append", default=[], help="当前例外条件，可重复")
    compose.add_argument("--dependency", action="append", default=[], help="本次明确获准核验的档案相对引用")
    approve = command("approve", "按句和用途确认编排", write=True)
    approve.add_argument("--lines", nargs="+", required=True)
    approve.add_argument("--scope", choices=("edit", "voice", "both"), required=True)
    transfer = command("handoff", "只读交接已确认的指定句，需指定当前修订", write=True)
    transfer.add_argument("--lines", nargs="+", required=True)
    transfer.add_argument("--use", choices=("edit", "voice"), required=True)
    take = command("voice", "只补一句，核实句音，或按单独许可适配出镜片段", write=True)
    take.add_argument("operation", choices=voice.ACTIONS)
    take.add_argument("--line", required=True, help="当前编排中的一句，如 S02-L01")
    take.add_argument("--audio", help="核验的句音版本，出镜操作必填")
    shot = command("shot", "仅调整指定句的镜头选择，保留已锁口播", write=True)
    shot.add_argument("--line", required=True)
    shot.add_argument("--asset", required=True)
    shot.add_argument("--source-ms", type=json.loads, required=True, help="单个源区间 [起点,终点)")
    shot.add_argument("--reason", required=True, help="为什么换这个镜头")
    plan = command("plan", "生成剪辑单和抽看点", write=True)
    plan.add_argument("--asset", required=True)
    plan.add_argument("--segments", type=json.loads, required=True, help="按顺序保留的源区间，毫秒")
    plan.add_argument("--operations", type=json.loads, default=[], help="必须证明的连续实操区间，毫秒")
    plan.add_argument("--action-points-ms", type=json.loads, default=[], help="额外核对的源时间点，整数毫秒")
    plan.add_argument("--lines", nargs="+", help="有编排时按顺序指定已确认的原声句，局部只可预览")
    plan.add_argument("--repair-base", action="store_true", help="只做局改底片，未合入确认句音时不可交付")
    repair = command("repair", "在当前预览上局部修改画面、字幕、句音和混音", write=True)
    repair.add_argument("--request", type=json.loads, required=True, help="传一个含 op 的局改请求")
    repair.add_argument("--accept", help="接受本次单句替换提案的指纹")
    command("confirm", "确认当前内容和剪辑单", write=True)
    command("preview", "输出原声预览", write=True)
    command("final", "输出当前平台待审版", write=True)
    review = command("review", "记录人工复核覆盖和结论", write=True)
    review.add_argument("--verdict", choices=("reviewed", "needs_changes", "partial"), required=True,
                        help="通过须看和听都覆盖 delivery.review_windows_ms，返修或未完成可只报一项")
    review.add_argument("--watched", type=json.loads, default=[], help="实际连续观看的成片毫秒区间，不含抽帧")
    review.add_argument("--frames-ms", type=json.loads, default=[], help="只看静帧的成片时点列表，不计入观看时长")
    review.add_argument("--visual-mode", choices=("frames", "continuous", "mixed"),
                        help="只看静帧、连续观看或两者分别登记。仅看静帧不能通过")
    review.add_argument("--heard", type=json.loads, default=[], help="实际听过的成片毫秒区间列表")
    review.add_argument("--issue", type=json.loads, action="append", default=[],
                        help="待修问题 JSON，含 channel（audio 或 video）、at_ms、note，可重复")
    review.add_argument("--note", required=True, help="复核结论或返修问题")
    command("package", "核对复核记录并为当前平台生成交付清单", write=True)
    return p


def dispatch(a):
    op = a.action
    if op == "doctor":
        return edit.capabilities()
    if op == "route":
        return route(a.intent, a.locked, a.located)
    if op == "gallery":
        reader = gallery_links.Reader(a)
        result = gallery.dispatch(a, reader=reader)
        return {**result, "withheld": reader.withheld}
    if op == "insights":
        return insights.dispatch(a)
    if op == "techniques":
        return techniques.dispatch(a)
    if op == "learn":
        return learning.dispatch(a)
    if op == "library":
        return library.dispatch(a)
    if op == "profile":
        return profile.dispatch(a)
    if op == "init":
        return storage.initialize(a.root)
    root = storage.root_for(a.root)
    if op == "create":
        return storage.create(root, a.title, a.platform, a.series, a.previous)
    if op == "identify":
        return storage.identify(root, a.directory)
    with directory_lock(storage.locate(root, a.id)):
        if op == "resume":
            return storage.resume(root, a.id)
        if op == "recover":
            return storage.recover(root, a.id, a.snapshot)
        project = storage.Project(root, a.id, getattr(a, "base", None))
        if op == "overview":
            return storage.overview(project)
        if op == "status":
            result = handoff.status(project, line=a.line)
            if a.reference:
                result["reference"] = learning.read_reference(root, a.reference)
            return result
        if op == "voice":
            return casting.run(project, a.operation, a.line, a.audio)
        if op == "repair":
            if not edit.capabilities()["available"]["media_cli"]:
                return {"ok": False, "status": "plan_only", "error": "缺少本地媒体端", "base": project.base,
                        "plan": project.data["plan"], "native": "replacement_only"}
            from . import revision
            return revision.dispatch(project, a.request, a.accept)
        if (project.data["delivery"] and op in ("confirm", "final", "review", "package")
                and (op != "confirm" or project.data["confirmed"] == edit.approval(project))):
            current = handoff.status(project)
            if current.get("blocked"):
                raise ValueError(current["blocked"])
        if op == "title":
            return project.commit(title=storage.name(a.title), confirmed=None, delivery=None, package=None)
        if op == "decide":
            return profile.decide(project, a)
        if op == "restore":
            return project.restore(a.snapshot)
        if op == "scan":
            return assets.scan(project, a.category)
        if op == "grant":
            return assets.authorize(project, a.asset, a.catalog, a.kind, a.use, a.permit, a.proof,
                                    a.category, a.conditions)
        if op == "brief":
            return story.brief(project, a.category, a.assets, a.blind)
        if op == "compose":
            advice = profile.for_direction(project, a)
            if advice and not advice["ok"]:
                return advice
            return direction.compose(project, None if a.adopt else a.payload, adopt=a.adopt,
                                     accept=a.accept, check=a.check, advice=advice)
        if op == "approve":
            return direction.approve(project, a.lines, a.scope)
        if op == "handoff":
            return casting.attach(project, direction.handoff(project, a.lines, a.use))
        if op == "shot":
            return direction.shot(project, a.line, a.asset, a.source_ms, a.reason)
        if op == "plan":
            return edit.plan(project, a.asset, a.segments, a.operations, a.action_points_ms, a.lines,
                             repair_base=a.repair_base)
        if op == "confirm":
            return edit.confirm(project)
        if op in ("preview", "final"):
            return edit.render(project, op)
        if op == "review":
            return handoff.review(project, a.verdict, a.watched, a.heard, a.note,
                                  frames=a.frames_ms, mode=a.visual_mode, issues=a.issue)
        if op == "package":
            return handoff.package(project)
    raise ValueError("未知操作")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.action == "compose" and not args.adopt:
            if sys.stdin.isatty():
                raise ValueError("请通过标准输入传入编排 JSON")
            args.payload = sys.stdin.buffer.read()
        result = {"ok": True, **dispatch(args)}
        if (args.action != "status" and "directory" in result
                and any(result.get(k) for k in ("delivery", "arrangement", "repairs"))):
            root = storage.root_for(args.root)
            with directory_lock(storage.locate(root, args.id)):
                current = storage.Project(root, args.id, result["base"])
                result.update(handoff.status(current))
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, OverflowError,
            subprocess.SubprocessError) as exc:
        result = {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
