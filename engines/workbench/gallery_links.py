"""Bind the offline view to existing workbench registers. No gallery-owned asset catalogue."""
from __future__ import annotations

from . import assets, insight_store, insights, library, observations, storage, techniques
from .gallery.sources import ORIGINS
from .library import require


class Reader:
    """Read only the selected partitions before acquiring the gallery writer lock."""

    def __init__(self, args):
        self.project = args.id
        self.snapshot, self.permit = args.snapshot, args.permit
        require((self.snapshot is None and self.permit is None) or (self.snapshot and self.permit),
                "请一并指定观察快照与许可编号")
        self.inputs = {}
        self.projects = {}
        self.withheld = {}

    def pin(self, path):
        if path not in self.inputs:
            self.inputs[path] = assets.stamp(path) if path.exists() else None
        return self.inputs[path]

    def bind(self, store):
        # The observation service takes the root lock itself. Bridge the read/write gap
        # with file identities, then guard them again at publication.
        for path, stamp in self.inputs.items():
            require(store.watch(path) == stamp, "来源或许可已改变，请重新刷新")
        return self.projects

    def linked(self, root, kind, row):
        src = row["source"]
        item = {k: row[k] for k in ("id", "revision", "name", "summary")}
        if "url" in src:
            library.source(root, row)
            return dict(item, kind=kind, source=src["url"], preview={"allowed": False})
        pid, category = src["project"], src["category"]
        if self.project and pid != self.project:
            return None
        if pid not in self.projects:
            project = storage.Project(root, pid)
            self.pin(project.path)
            self.pin(project.state)
            self.pin(project.pending)
            project.unchanged()
            if project.data.get("arrangement"):
                self.pin(storage.local(project.folder, storage.SCRIPT))
            self.projects[pid] = project
        project = self.projects[pid]
        self.pin(storage.local(project.folder, f"素材/登记/{storage.MEDIA[category]}.json"))
        _, current = library.source(root, row, project=project)
        origin = ORIGINS[current["grant"]["kind"]]
        preview = {"project": pid, "asset": src["asset"], "type": category,
                   "grant_sha256": src["grant_sha256"]}
        if category != "image":
            preview["range_ms"] = row["source_ms"]
        item.update(kind=kind, project=pid, source=origin, category=origin, preview=preview,
                    scope="仅按登记范围查看，跨期使用须重新核对")
        if kind == "history":
            item.update(version=src["asset"], category="历史作品")
        if kind == "reference":
            item["focus"] = row["summary"]
        if category == "audio" and kind not in ("music", "sfx"):
            # An audio reference must never cause implicit sound in a visual section.
            item["preview"] = None
        return item

    def __call__(self, root, kind):
        key = "work" if kind == "history" else kind
        self.pin(library.register_path(root, key))
        _, raw, rows = library.records(root, key)
        cards = techniques.list_cards(root) if kind == "technique" else []
        for row in rows:
            if not row["active"]:
                continue
            require(row["kind"] == key, "引用分区与登记不符")
            try:
                item = self.linked(root, kind, row)
            except assets.Ineligible:
                self.withheld[kind] = self.withheld.get(kind, 0) + 1
                continue
            if item:
                cards.append(item)
        if kind == "history" and self.snapshot:
            if self.pin(insight_store.withdrawal(root, self.snapshot)) is not None:
                self.withheld[kind] = self.withheld.get(kind, 0) + 1
                return cards
            self.pin(storage.local(root, insight_store.INDEX))
            self.pin(storage.local(root, insight_store.snapshot(self.snapshot)))
            try:
                cards.extend(insights.cards(root, self.snapshot, self.permit)["cards"])
            except observations.Denied:
                self.withheld[kind] = self.withheld.get(kind, 0) + 1
        elif raw is None and self.project and kind not in ("reference", "technique"):
            # No shared partition yet. An empty or revoked partition must never fall back.
            return None
        return cards
