"""Editable navigation and comparisons; immutable scientific records stay untouched."""

import copy
from datetime import datetime, timezone
import json
import re
import uuid

from .store import identity


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class WorkspaceConflict(ValueError):
    pass


class Workspace:
    def __init__(self, registry):
        self.registry = registry
        self.store = registry.store

    def models(self):
        s = self.store
        models = s.all("models")
        checkpoints = s.all("checkpoints")
        numbers = {row["model_id"]: row for row in s.db.execute("SELECT * FROM model_records")}
        run_models = dict(self.registry.config.get("run_models", {}))
        for reg in self.registry.registrations():
            run_models.update({rid: reg["model_id"] for rid in reg["run_ids"]})
        result = {}
        for m in models:
            mid = m["id"]
            rec = numbers[mid]
            custom = json.loads(rec["document"])
            training = m.get("training", {})
            init = training.get("initialization")
            source = init if isinstance(init, dict) else {}
            path = source.get("checkpoint", "")
            runs = re.findall(r"20\d\d-\d\d-\d\d_\d{6}_[^/]+", path)
            parent = run_models.get(runs[0]) if runs else None
            exact = [c for c in checkpoints if c.get("path") == path and path]
            step = source.get("source_microstep")
            checksum = source.get("checkpoint_sha256")
            by_hash = (
                [
                    c
                    for c in checkpoints
                    if c.get("verified")
                    and c.get("weights") == checksum
                    and c.get("step") == step
                    and checksum
                    and step is not None
                ]
                if not exact
                else []
            )
            matched = exact or by_hash
            if len({c["model_id"] for c in matched}) == 1:
                parent = matched[0]["model_id"]
            candidates = matched or [
                c for c in checkpoints if c["model_id"] == parent and c.get("step") == step
            ]
            parent = parent if parent in numbers and parent != mid else None
            kind = (
                "baseline"
                if m.get("family") == "Coadd" or mid == "coadd"
                else ("finetune" if path else "base" if init == "fresh" else "unknown")
            )
            result[mid] = {
                "model_no": rec["model_no"],
                "display_name": custom.get("display_name", ""),
                "revision": custom.get("revision", 0),
                "training_type": kind,
                "parent_model_no": numbers[parent]["model_no"] if parent else None,
                "parent_model_id": parent,
                "parent_step": step,
                "parent_checkpoint_id": (
                    candidates[0]["id"] if parent and len(candidates) == 1 else None
                ),
                "parent_checkpoint_path": path,
                "parent_checkpoint_sha256": source.get("checkpoint_sha256"),
                "parent_evidence": (
                    "checkpoint_path"
                    if exact
                    else (
                        "verified_checkpoint_sha256_and_step"
                        if by_hash and parent
                        else "registered_run_and_step" if parent else "unresolved" if path else None
                    )
                ),
                "training_runs": s.meta("training_links", {}).get(mid, []),
                "evaluated_step": max(
                    (c.get("step") or 0 for c in checkpoints if c["model_id"] == mid), default=None
                ),
            }
        for mid, record in result.items():
            seen = {mid}
            parent = record["parent_model_id"]
            while parent and parent not in seen:
                seen.add(parent)
                record["root_model_no"] = result[parent]["model_no"]
                parent = result[parent]["parent_model_id"]
        return result

    def rename_model(self, number, name, expected):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            raise ValueError("实验简称需为 1–120 个字符")
        with self.registry.lock, self.store.db:
            row = self.store.db.execute(
                "SELECT document FROM model_records WHERE model_no=?", (int(number),)
            ).fetchone()
            if row is None:
                raise KeyError(number)
            old = json.loads(row[0])
            if old.get("revision", 0) != expected:
                raise WorkspaceConflict("模型已在其他窗口修改，请刷新后重试")
            doc = {**old, "display_name": name.strip(), "revision": expected + 1}
            self.store.db.execute(
                "UPDATE model_records SET document=? WHERE model_no=?",
                (json.dumps(doc, ensure_ascii=False), int(number)),
            )
            self.store.bump()
            return doc

    def group_continuation(self, source_no, target_no):
        """Group a registered continuation without rewriting any scientific identity."""
        with self.registry.lock, self.store.db:
            details = self.models()
            by_number = {d["model_no"]: mid for mid, d in details.items()}
            source, target = by_number[int(source_no)], by_number[int(target_no)]
            aliases = self.store.meta("model_groups", {})
            if aliases.get(source, {}).get("target") == target:
                return aliases[source]
            if source == target or source in aliases or target in aliases:
                raise ValueError("Continuation already grouped or invalid target")
            if source in {a["target"] for a in aliases.values()}:
                raise ValueError("Cannot move a group that already contains continuations")
            if details[source]["parent_model_id"] != target:
                raise ValueError("Only a verified direct continuation can join its parent")
            model = self.store.get("models", source)
            mode = model.get("training", {}).get("initialization", {}).get("mode", "")
            if not mode.startswith("full_state_continue"):
                raise ValueError("Requires a full-state continuation, not a fresh finetune")
            record = dict(
                source=source,
                target=target,
                source_no=int(source_no),
                target_no=int(target_no),
                transition_step=details[source]["parent_step"],
                created_at=timestamp(),
            )
            aliases[source] = record
            self.store.set_meta("model_groups", aliases)
            self.store.bump()
            return record

    def grouped_overview(self, overview):
        """Navigation projection; raw records and saved result/comparison IDs remain valid."""
        aliases = self.store.meta("model_groups", {})
        if not aliases:
            return overview
        overview["model_aliases"] = {source: value["target"] for source, value in aliases.items()}
        models = {m["id"]: m for m in overview["models"]}
        details = overview["model_details"]
        for source, record in aliases.items():
            target = record["target"]
            dest = details[target]
            dest.setdefault("segments", []).append(
                dict(
                    model_id=source,
                    model_no=record["source_no"],
                    transition_step=record["transition_step"],
                    label=models[source]["label"],
                    training=models[source].get("training", {}),
                )
            )
            dest["training_runs"] = sorted(
                {
                    r["run_id"]: r for r in dest["training_runs"] + details[source]["training_runs"]
                }.values(),
                key=lambda r: r["run_id"],
            )
            dest["evaluated_step"] = max(
                dest["evaluated_step"] or 0, details[source]["evaluated_step"] or 0
            )
            dest.setdefault("previous_model_numbers", []).append(record["source_no"])
            tags = overview["model_tags"]
            tags[target] = list(dict.fromkeys(tags.get(target, []) + tags.get(source, [])))
        for key in ("results", "checkpoints", "field_results", "visuals"):
            for row in overview[key]:
                source = row["model_id"]
                if source in aliases:
                    row["source_model_id"] = source
                    row["source_model_no"] = aliases[source]["source_no"]
                    row["model_id"] = aliases[source]["target"]
        overview["models"] = [m for m in overview["models"] if m["id"] not in aliases]
        for source in aliases:
            del details[source]
        return overview

    def migrate_bookmarks(self):
        """Idempotently import each bookmark, preserving all old URLs and distinct views."""
        with self.registry.lock, self.store.db:
            done = self.store.meta("workspace_bookmarks", [])
            for path in sorted(self.registry.state.glob("comparison-*.json")):
                if path.name in done:
                    continue
                b = json.loads(path.read_text())
                eid = b["experiments"][0]
                if eid.startswith("comparison:"):
                    cid, facet = eid.rsplit(":", 1)
                    old = self.store.get("comparisons", cid)
                else:
                    old, facet = {"legacy_id": eid, "result_ids": []}, "0"
                cid = identity("comparison", ["bookmark", path.name])
                doc = {
                    **copy.deepcopy(old),
                    "id": cid,
                    "name": b["name"],
                    "saved": True,
                    "revision": 1,
                    "archived": False,
                    "view_state": b,
                    "facet": int(facet),
                    "created_at": b.get("date", timestamp()),
                    "updated_at": b.get("date", timestamp()),
                    "migrated_from": path.name,
                    "history": [],
                }
                self.store.put("comparisons", doc)
                done.append(path.name)
            self.store.set_meta("workspace_bookmarks", done)
            self.store.bump()

    def list_comparisons(self):
        return sorted(
            self.store.all("comparisons"),
            key=lambda c: c.get("updated_at", c.get("created_at", "")),
            reverse=True,
        )

    def open(self, identifier):
        doc = self.store.get("comparisons", identifier)
        if doc.get("legacy_id"):
            return dict(comparison=doc, facets=[])
        projected = self.registry.compare(
            doc["result_ids"],
            doc["name"],
            doc.get("allow_profiles", False),
            follow_latest=doc.get("follow_latest", False),
            comparison_id=identifier,
        )
        for facet in projected["facets"]:
            self.decorate(facet, doc)
        return dict(comparison=doc, facets=projected["facets"])

    def seed_reference(self, rid, seeds):
        """Map a resolved latest result back to the comparison's stable member."""
        if rid in seeds:
            return rid
        for seed in seeds:
            row = self.store.get("results", seed)
            seen = set()
            while row.get("superseded_by"):
                if row["id"] in seen:
                    raise ValueError("Cyclic result supersession")
                seen.add(row["id"])
                row = self.store.get("results", row["superseded_by"])
            if row["id"] == rid:
                return seed
        current = self.store.get("results", rid)
        return next(
            (
                seed
                for seed in seeds
                if all(
                    self.store.get("results", seed).get(k) == current.get(k)
                    for k in ("model_id", "case_id", "inference_id", "evaluation_id")
                )
            ),
            rid,
        )

    def decorate(self, facet, doc):
        facet["comparison"] = {k: v for k, v in doc.items() if k != "history"}
        facet["saved_view_state"] = doc.get("view_state", {})
        settings = doc.get("arm_settings", {})
        palette = [
            "#4cd6c1",
            "#f9ba69",
            "#a69afa",
            "#fa809d",
            "#70b5ff",
            "#cedb77",
            "#eb92ee",
            "#89d6ff",
            "#e0aa8c",
            "#aaaaaa",
        ]
        slots = doc.get("color_slots", doc.get("result_ids", []))
        colors = {}
        visible = doc.get("view_state", {}).get("visible_result_ids")
        resolved_visible = []
        for arm, rid in facet.get("arm_result_ids", {}).items():
            reference = rid
            if rid not in slots:
                reference = self.seed_reference(rid, slots)
            if visible is not None and reference in visible:
                resolved_visible.append(rid)
            pref = settings.get(reference, {})
            if pref.get("label"):
                facet["models"][arm] = pref["label"]
            colors[arm] = (
                pref.get("color")
                or palette[(slots.index(reference) if reference in slots else 0) % len(palette)]
            )
        facet["arm_colors"] = colors
        if visible is not None:
            facet["saved_view_state"] = {
                **facet["saved_view_state"],
                "visible_result_ids": resolved_visible,
            }

    def save(self, data):
        with self.registry.lock, self.store.db:
            old = self.store.get("comparisons", data["id"]) if data.get("id") else {}
            revision = old.get("revision", 0)
            if old and data.get("expected_revision") != revision:
                raise WorkspaceConflict("比较已在其他窗口修改，请刷新后重试")
            name = data.get("name", old.get("name", ""))
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
                raise ValueError("比较名称需为 1–120 个字符")
            ids = data.get("result_ids", old.get("result_ids", []))
            if not isinstance(ids, list) or any(not isinstance(v, str) for v in ids):
                raise ValueError("Invalid result references")
            ids = list(dict.fromkeys(ids))
            legacy = data.get("legacy_id", old.get("legacy_id"))
            if ids and (
                not old
                or ids != old.get("result_ids")
                or any(
                    data.get(k, old.get(k)) != old.get(k)
                    for k in ("allow_profiles", "follow_latest")
                )
            ):
                self.registry.compare(
                    ids, name, data.get("allow_profiles", old.get("allow_profiles", False))
                )
            elif not ids and not legacy:
                raise ValueError("至少选择一个评测结果")
            if legacy and legacy not in {
                e["id"] for e in self.registry.catalog.document.get("experiments", [])
            }:
                raise ValueError("历史比较入口不存在")
            doc = copy.deepcopy(old)
            for field in (
                "description",
                "view_state",
                "arm_settings",
                "follow_latest",
                "allow_profiles",
                "pinned",
                "facet",
            ):
                if field in data:
                    doc[field] = copy.deepcopy(data[field])
            if not isinstance(doc.get("view_state", {}), dict) or not isinstance(
                doc.get("arm_settings", {}), dict
            ):
                raise ValueError("Invalid view settings")
            if len(str(doc.get("description", ""))) > 4000:
                raise ValueError("备注过长")
            for pref in doc.get("arm_settings", {}).values():
                if not isinstance(pref, dict) or (
                    pref.get("color") and not re.fullmatch(r"#[0-9a-fA-F]{6}", pref["color"])
                ):
                    raise ValueError("Invalid arm color")
            slots = list(old.get("color_slots", old.get("result_ids", data.get("color_slots", []))))
            if any(not isinstance(rid, str) for rid in slots):
                raise ValueError("Invalid color references")
            slots += [rid for rid in ids if rid not in slots]
            history = list(old.get("history", []))
            if old:
                history.append({k: v for k, v in old.items() if k != "history"})
            view = doc.get("view_state", {})
            if (
                "arms" in view
                and "visible_result_ids" not in view
                and old.get("result_ids")
                and ids != old["result_ids"]
            ):
                previous = self.open(old["id"])["facets"]
                if previous:
                    mapping = previous[min(old.get("facet", 0), len(previous) - 1)][
                        "arm_result_ids"
                    ]
                    view["visible_result_ids"] = [mapping[a] for a in view["arms"] if a in mapping]
            if "visible_result_ids" in view:
                if doc.get("follow_latest"):
                    view["visible_result_ids"] = [
                        self.seed_reference(rid, ids) for rid in view["visible_result_ids"]
                    ]
                added = [rid for rid in ids if rid not in old.get("result_ids", [])] if old else []
                view["visible_result_ids"] = list(
                    dict.fromkeys([r for r in view["visible_result_ids"] if r in ids] + added)
                )
            doc.update(
                id=old.get("id") or "comparison:" + uuid.uuid4().hex,
                name=name.strip(),
                result_ids=ids,
                legacy_id=legacy,
                color_slots=slots,
                saved=True,
                archived=bool(data.get("archived", old.get("archived", False))),
                revision=revision + 1,
                created_at=old.get("created_at", timestamp()),
                updated_at=timestamp(),
                history=history,
                mode="results" if ids else "legacy",
            )
            self.store.put("comparisons", doc)
            self.store.bump()
            return doc
