"""Registry operations and compatibility projections for existing plot/image components."""

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading

from astro_viewer.catalog import compact, digest, read_json
from astro_viewer.sampling import sampling_warnings
from .identity import describe, metadata, semantic_config, source_for
from .store import Store, encoded, identity
from .baselines import current_recommendations, deduplicate_coadd_options, eligible, policy_for


def now():
    return datetime.now(timezone.utc).isoformat()


class Registry:
    def __init__(self, catalog, state, config=None):
        self.state = Path(state)
        self.state.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.state / "registry.sqlite")
        self.lock = self.store.lock
        self.refresh_lock = threading.Lock()
        self.catalog = catalog
        self.config = config or self.store.meta("config", {})
        saved = self.store.meta("catalog")
        if saved:
            catalog.roots.update(saved["roots"])
            catalog.resources.update(saved["resources"])
        # Generated metadata is portable; scientific roots retain their registered bindings.
        self.alias = "registry-generated"
        catalog.roots[self.alias] = str(self.state / "generated")
        (self.state / "generated").mkdir(exist_ok=True)
        self.store.set_meta("config", self.config)
        for mid, model in self.config.get("models", {}).items():
            self.store.put("models", dict(model, id=mid))
        self.refresh_sampling_warnings()
        self.store.db.commit()
        from .workspace import Workspace

        self.workspace = Workspace(self)
        from .reports import Reports

        self.reports = Reports(self)

    def refresh_sampling_warnings(self):
        """Annotate the service index, keeping scientific files and identities intact."""
        rows = self.store.all("results")
        for row in rows:
            sampling_warnings(row["source"])
        by_case = {}
        for row in rows:
            warnings = sampling_warnings(row["source"])
            if warnings:
                by_case[row["case_id"]] = warnings
        changed = False
        for row in rows:
            row["sampling_warnings"] = by_case.get(row["case_id"], [])
            changed |= self.store.put("results", row)
        if changed:
            self.store.bump()

    def json(self, value):
        with self.lock:
            name = digest(value) + ".json"
            path = self.state / "generated" / name
            if not path.exists():
                temp = path.with_suffix(".tmp")
                temp.write_text(encoded(value))
                temp.replace(path)
            return self.catalog.add(self.alias, name)

    def persist(self):
        self.store.set_meta(
            "catalog", {"roots": self.catalog.roots, "resources": self.catalog.resources}
        )

    def ingest_entry(self, entry):
        s = self.store
        provenance = (
            read_json(self.catalog.locate(entry["provenance"])) if entry.get("provenance") else {}
        )
        selected = entry.get("statistics", {}).get("all") or next(
            iter(entry.get("statistics", {}).values()), {}
        )
        if not selected.get("curves"):
            return []
        stats = {key: read_json(self.catalog.locate(rid)) for key, rid in selected.items()}
        added = []
        for key, series in stats["curves"].get("series", {}).items():
            if not isinstance(series, dict) or not series.get("rows"):
                continue
            arm, k = series["model"], int(series["k"])
            source = source_for(entry, series, provenance)
            meta = metadata(source)
            population_entry = dict(entry)
            count = stats["curves"].get("evaluation_groups") or meta.get("groups")
            count = count or source.get("summary", {}).get("groups")
            count = count or meta.get("summary", {}).get("groups")
            if count and count < 100:
                population_entry.setdefault("population", ["subset", count, entry["id"]])
            model, ckpt, dataset, case, inference, route = describe(
                population_entry,
                series,
                source,
                self.config,
                model_lookup=lambda identifier: s.get("models", identifier),
            )
            raw_config = source.get("summary", {}).get("configuration") or meta.get(
                "summary", {}
            ).get("configuration")
            ep = source.get("evaluation") or meta.get("evaluation")
            if not ep and source.get("step"):
                ep = str(Path(source["step"]) / "evaluation")
            if not raw_config and ep and (Path(ep) / "summary.json").exists():
                raw_config = read_json(Path(ep) / "summary.json").get("configuration")
            evaluation = dict(
                kind="evaluation",
                configuration=semantic_config(raw_config or {}),
                bins=[[r["mag_min"], r["mag_max"]] for r in series["rows"]],
                verified=bool(raw_config),
            )
            if not raw_config:
                evaluation["unverified_scope"] = entry.get("experiment_id", entry["id"])
            evaluation["id"] = identity("evaluation", evaluation)
            for table, doc in [
                ("models", model),
                ("datasets", dataset),
                ("test_cases", case),
                ("profiles", inference),
                ("profiles", evaluation),
            ]:
                # Never replace a richer registered model with a display-only legacy label.
                if table == "models":
                    try:
                        old = s.get(table, doc["id"])
                        if old.get("training"):
                            doc = old
                    except KeyError:
                        pass
                s.put(table, doc)
            if ckpt:
                s.put("checkpoints", ckpt)
            curves = {**series, "model": arm, "k": k}
            boxes = stats.get("forced_boxplots", {}).get("series", {}).get(key)
            depths = [
                r
                for r in stats.get("summary", {}).get("rows", [])
                if r.get("k") == k and r.get("model") == arm
            ]
            science = dict(
                curves=series["rows"],
                boxes=boxes.get("rows") if boxes else None,
                depths={r["metric"]: r.get("absolute_depth") for r in depths},
            )
            rid = identity(
                "result",
                [
                    ckpt["id"] if ckpt else model["id"],
                    case["id"],
                    inference["id"],
                    evaluation["id"],
                    science,
                ],
            )
            preview = {}
            for gid, g in entry.get("groups_data", {}).items():
                if key in g["panels"]:
                    preview[gid] = {
                        "truth": g.get("truth"),
                        "truth_image": g.get("truth_image"),
                        "panel": g["panels"][key],
                    }
            doc = dict(
                id=rid,
                model_id=model["id"],
                checkpoint_id=ckpt["id"] if ckpt else None,
                case_id=case["id"],
                inference_id=inference["id"],
                evaluation_id=evaluation["id"],
                label=entry.get("models", {}).get(arm, arm),
                step=ckpt.get("step") if ckpt else None,
                k=k,
                route=route,
                date=entry.get("date"),
                groups=count,
                truth_sources=stats["curves"].get("truth_sources"),
                band=entry.get("bands", []),
                scope="preflight" if count and count < 100 else "formal" if count else "unknown",
                curves=curves,
                boxes=boxes,
                depths=depths,
                preview=preview,
                shape=entry.get("image_shape_yx"),
                coordinates=entry.get("coordinates"),
                source=compact(source),
                source_arm=arm,
                fullfield=[
                    f
                    for f in entry.get("fullfield", [])
                    if f.get("model") == arm and f.get("k", k) == k
                ],
                fullfield_provenance=entry.get("fullfield_provenance", {}),
                aperture_depths=[
                    v
                    for v in (entry.get("aperture_depths") or {}).get("all", [])
                    if v.get("k") == k and v.get("model") == arm
                ],
                policy=(entry.get("model_policies") or {}).get(arm),
                components={
                    "statistics": "ready",
                    "mock": "ready" if preview else "unavailable",
                    "fullfield": "ready" if entry.get("fullfield") else "pending",
                },
                verified=case["verified"] and evaluation["verified"],
                component_errors=entry.get("component_errors", {}),
                sampling_warnings=sampling_warnings(source),
            )
            if model["id"] == "coadd":
                from astro_viewer.hsc_depth import reference_for

                doc["aperture_depths"] = (
                    reference_for(self.config, source, count) or doc["aperture_depths"]
                )
            try:
                old = s.get("results", rid)
                for field in ("superseded_by", "supersession_reason"):
                    if old.get(field):
                        doc[field] = old[field]
                # An exact result may acquire same-evaluation previews/full-field later.
                for field in ("preview", "fullfield", "fullfield_provenance"):
                    if not doc[field]:
                        doc[field] = old[field]
                doc["components"]["mock"] = "ready" if doc["preview"] else "unavailable"
                doc["components"]["fullfield"] = "ready" if doc["fullfield"] else "pending"
            except KeyError:
                pass
            for component in doc["component_errors"]:
                doc["components"][component] = "error"
            field_ids = []
            for field in doc["fullfield"]:
                if not field.get("field_input"):
                    continue
                fi = field["field_input"]
                ds = dict(
                    id=identity("dataset", ["fullfield", fi["source_pool_sha256"]]),
                    label=fi["field"],
                    bands=doc["band"],
                    verified=bool(fi["source_pool_sha256"]),
                )
                fc = dict(
                    id=identity("case", fi),
                    dataset_id=ds["id"],
                    kind="fullfield",
                    label=fi["field"] + " · full-field",
                    input=fi,
                    verified=ds["verified"],
                    k=len(fi.get("frame_indices") or []),
                )
                fp = dict(kind="inference", **field["field_profile"])
                fp["id"] = identity("inference", fp)
                for table, value in (("datasets", ds), ("test_cases", fc), ("profiles", fp)):
                    s.put(table, value)
                fr = dict(
                    id=identity(
                        "field",
                        [ckpt["id"] if ckpt else "coadd", fc["id"], fp["id"], field["resource"]],
                    ),
                    model_id=model["id"],
                    checkpoint_id=ckpt["id"] if ckpt else None,
                    case_id=fc["id"],
                    inference_id=fp["id"],
                    artifact=field,
                )
                s.put("field_results", fr)
                field_ids.append(fr["id"])
            doc["field_result_ids"] = field_ids
            s.put("results", doc)
            s.db.execute(
                "INSERT OR REPLACE INTO origins VALUES(?,?,?)",
                (
                    rid,
                    entry["id"] + ":" + key,
                    encoded({"entry": entry["id"], "series": key, "source": compact(source)}),
                ),
            )
            added.append(rid)
        baselines = [rid for rid in added if s.get("results", rid)["source_arm"] == "coadd"]
        for rid in added:
            doc = s.get("results", rid)
            if doc["model_id"] != "coadd":
                doc["recommended_baselines"] = baselines
                s.put("results", doc)
        return added

    def migrate(self):
        s = self.store
        with self.lock, s.db:
            if s.meta("legacy_migrated"):
                return s.meta("migration_report")
            mappings = []
            for e in self.catalog.document.get("experiments", []):
                ids = self.ingest_entry(e)
                s.put(
                    "comparisons",
                    dict(
                        id="legacy:" + e["id"],
                        name=e["title"] + " · " + e.get("tag", ""),
                        legacy_id=e["id"],
                        result_ids=ids,
                        created_at=e.get("date"),
                        mode="legacy",
                    ),
                )
                mappings.append(
                    {"entry": e["id"], "results": ids, "status": "mapped" if ids else "legacy-only"}
                )
            report = dict(
                status="succeeded",
                entries=len(mappings),
                mappings=mappings,
                results=len(s.all("results")),
                models=len(s.all("models")),
                unverified_results=sum(not r["verified"] for r in s.all("results")),
                copied_scientific_image_bytes=0,
            )
            s.set_meta("legacy_migrated", True)
            s.set_meta("migration_report", report)
            self.persist()
            s.bump()
            return report

    def overview(self):
        with self.lock:
            s = self.store
            results = [r for r in s.all("results") if eligible(r)]
            fields = (
                "id",
                "model_id",
                "checkpoint_id",
                "case_id",
                "inference_id",
                "evaluation_id",
                "label",
                "step",
                "k",
                "route",
                "date",
                "groups",
                "band",
                "scope",
                "components",
                "component_errors",
                "verified",
                "sampling_warnings",
                "photometry_policy_results",
            )
            overview = dict(
                revision=s.meta("revision"),
                models=s.all("models"),
                model_tags=s.meta("model_tags", {}),
                model_navigation=s.model_navigation(),
                model_details=self.workspace.models(),
                checkpoints=s.all("checkpoints"),
                report_counts=self.reports.counts(),
                report_revision=s.meta("report_revision", 0),
                datasets=s.all("datasets"),
                field_results=s.all("field_results"),
                visuals=list(s.meta("hsc_visuals", {}).values()),
                test_cases=s.all("test_cases"),
                profiles=s.all("profiles"),
                results=[{k: r.get(k) for k in fields} for r in results],
                preferred_comparison_ids=self.catalog.document.get("preferred_comparison_ids", []),
                comparisons=[
                    {k: v for k, v in c.items() if k != "result_ids"}
                    | {"result_count": len(c.get("result_ids", []))}
                    for c in s.all("comparisons")
                ],
                registrations=self.registrations(),
            )
            return self.workspace.grouped_overview(overview)

    def tag_model(self, identifier, tags, expected=None):
        """Editable discovery metadata, separate from immutable scientific identity."""
        if not isinstance(tags, list) or len(tags) > 20:
            raise ValueError("Provide at most 20 tags")
        clean = []
        for tag in tags:
            if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 48:
                raise ValueError("Each tag must contain 1–48 characters")
            tag = tag.strip()
            if any(ord(c) < 32 for c in tag):
                raise ValueError("Tags cannot contain control characters")
            if tag.casefold() not in {t.casefold() for t in clean}:
                clean.append(tag)
        with self.lock, self.store.db:
            self.store.get("models", identifier)
            saved = self.store.meta("model_tags", {})
            if expected is not None and saved.get(identifier, []) != expected:
                raise ValueError("Tags changed in another window; refresh and retry")
            if saved.get(identifier, []) != clean:
                saved[identifier] = clean
                self.store.set_meta("model_tags", saved)
                self.store.bump()
            return {"id": identifier, "tags": clean}

    def result(self, identifier):
        with self.lock:
            doc = self.store.get("results", identifier)
            doc["origins"] = [
                json.loads(row[0])
                for row in self.store.db.execute(
                    "SELECT document FROM origins WHERE result_id=? ORDER BY source", (identifier,)
                )
            ]
            return doc

    def registrations(self):
        return [
            dict(json.loads(r["document"]), version=r["version"])
            for r in self.store.db.execute("SELECT * FROM registrations ORDER BY id")
        ]

    def register(self, spec, dry_run=False, expected_version=None):
        if spec.get("schema") != "astro-viewer.registration.v2":
            raise ValueError("Expected registration.v2")
        if spec.get("adapter") not in {"jwst_fullmock", "hsc_fullmock"}:
            raise ValueError("Unsupported adapter")
        if not spec.get("id") or not spec.get("model_id") or not spec.get("run_ids"):
            raise ValueError("id, model_id and run_ids required")
        from .ingest import resolve_run, inventory

        if spec.get("model"):
            model = dict(spec["model"], id=spec["model_id"])
            if not model.get("label") or not model.get("training"):
                raise ValueError("Model label and immutable training strategy required")
            with self.lock:
                try:
                    existing = self.store.get("models", model["id"])
                except KeyError:
                    existing = None
                if existing and existing != model:
                    raise ValueError("Model strategy conflict; use a new model_id")
        else:
            with self.lock:
                model = self.store.get("models", spec["model_id"])
        for run in spec["run_ids"]:
            resolve_run(self.catalog, run)
        if not isinstance(spec.get("lanes"), list) or not spec["lanes"]:
            raise ValueError("Explicit lanes required; use flat for historical fullmock")
        if any(not re.fullmatch("[A-Za-z0-9_]+", x) for x in spec["lanes"]):
            raise ValueError("Invalid lane")
        with self.lock, self.store.db:
            old = self.store.db.execute(
                "SELECT * FROM registrations WHERE id=?", (spec["id"],)
            ).fetchone()
            old_doc = json.loads(old["document"]) if old else {}
            science_keys = (
                "schema",
                "id",
                "model_id",
                "adapter",
                "run_ids",
                "lanes",
                "allow_preflight",
            )
            same = old and all(old_doc.get(k) == spec.get(k) for k in science_keys)
            if old and not same and expected_version != old["version"]:
                raise ValueError("Registration conflict; expected_version required")
            report = {
                "id": spec["id"],
                "candidates": len(inventory(self.catalog, spec)),
                "dry_run": dry_run,
                "unchanged": bool(same),
            }
            if dry_run:
                return report
            if same:
                return report | {"version": old["version"]}
            self.store.put("models", model)
            version = old["version"] + 1 if old else 1
            doc = {
                **spec,
                "paused": False,
                "registered_at": now(),
                "last_check": None,
                "last_error": None,
            }
            self.store.db.execute(
                "INSERT OR REPLACE INTO registrations VALUES(?,?,?)",
                (spec["id"], version, encoded(doc)),
            )
            self.store.bump()
            return report | {"version": version}

    def register_bundle(self, run_id, relative, dry_run=False):
        """One-time import of an explicit, completed catalog; no run discovery."""
        from .ingest import resolve_run
        from astro_viewer.catalog import contained, file_hash

        path = contained(resolve_run(self.catalog, run_id), relative)
        bundle = read_json(path)
        if bundle.get("schema") != "astro-viewer.catalog.v1":
            raise ValueError("Expected a completed astro-viewer.catalog.v1 bundle")
        allowed = [Path(v).resolve() for v in self.catalog.roots.values()]
        roots = bundle.get("roots", {})
        for root in roots.values():
            if not any(Path(root).resolve().is_relative_to(base) for base in allowed):
                raise ValueError("Bundle root is outside registered storage")
        key = "bundle:" + file_hash(path)
        with self.lock, self.store.db:
            previous = self.store.meta(key)
            if previous:
                return dict(previous, unchanged=True)
            report = dict(
                entries=len(bundle.get("experiments", [])),
                dry_run=dry_run,
                source=str(path),
                copied_scientific_image_bytes=0,
            )
            if dry_run:
                return report
            # Namespaced location aliases cannot overwrite the running catalog bindings.
            aliases = {name: key + ":" + name for name in roots}
            self.catalog.roots.update({aliases[k]: v for k, v in roots.items()})
            for rid, resource in bundle.get("resources", {}).items():
                value = dict(resource, root=aliases[resource["root"]])
                if not contained(self.catalog.roots[value["root"]], value["relative"]).is_file():
                    raise FileNotFoundError(value["relative"])
                self.catalog.resources.setdefault(rid, value)
            ids = []
            for e in bundle.get("experiments", []):
                ids.extend(self.ingest_entry(e))
            if bundle.get("group_photometry_policies"):
                report["photometry_variant_result_ids"] = list(dict.fromkeys(ids))
                ids = self.group_photometry_policies(ids)
            report["result_ids"] = list(dict.fromkeys(ids))
            self.store.set_meta(key, report)
            self.persist()
            self.store.bump()
            return report

    def group_photometry_policies(self, ids):
        """Group proven identical detections; preserve every original measurement reference."""
        from .photometry import group_policies

        return group_policies(self, ids)

    def pause(self, identifier, paused, version):
        with self.lock, self.store.db:
            row = self.store.db.execute(
                "SELECT * FROM registrations WHERE id=?", (identifier,)
            ).fetchone()
            if not row or row["version"] != version:
                raise ValueError("Registration revision conflict")
            doc = json.loads(row["document"])
            doc["paused"] = bool(paused)
            self.store.db.execute(
                "UPDATE registrations SET document=?,version=version+1 WHERE id=?",
                (encoded(doc), identifier),
            )
            self.store.bump()
            return {"id": identifier, "paused": doc["paused"], "version": version + 1}

    def compare(
        self,
        ids,
        name="比较工作区",
        allow_profiles=False,
        save=False,
        follow_latest=False,
        comparison_id=None,
    ):
        with self.lock, self.store.db:
            ids = list(dict.fromkeys(ids))
            if not ids or len(ids) > 32:
                raise ValueError("Select 1–32 results")
            results = [self.store.get("results", rid) for rid in ids]
            branches = {r.get("source", {}).get("photometry_branch") for r in results}
            default_policy = next(iter(branches)) if len(branches) == 1 else None
            resolved = []
            for result in results:
                seen = set()
                while result.get("superseded_by"):
                    if result["id"] in seen:
                        raise ValueError("Cyclic result supersession")
                    seen.add(result["id"])
                    result = self.store.get("results", result["superseded_by"])
                resolved.append(result)
            results = resolved
            cid = comparison_id or identity("comparison", [ids, allow_profiles, follow_latest])
            # Old bookmarks can still name raw means. Resolve to a proven compatible
            # long-demo baseline, never combine its statistics with the old images.
            replacement = []
            available = self.store.all("results")
            for result in results:
                if eligible(result):
                    replacement.append(result)
                    continue
                candidates = [
                    r
                    for r in available
                    if r["model_id"] == "coadd"
                    and eligible(r)
                    and (r["case_id"], r["evaluation_id"])
                    == (result["case_id"], result["evaluation_id"])
                    and (policy_for(r.get("source", {}), r["k"]) or {}).get("policy")
                    == "asteris_long_demo_coadd_v1"
                ]
                if candidates:
                    replacement.append(sorted(candidates, key=lambda r: r["id"])[0])
            results = list({r["id"]: r for r in replacement}.values())
            if not results:
                raise ValueError("Raw mean coadd is excluded from comparisons")
            if follow_latest:
                available = self.store.all("results")
                fields = ("model_id", "case_id", "inference_id", "evaluation_id")
                results = [
                    max(
                        (x for x in available if all(x[f] == r[f] for f in fields)),
                        key=lambda x: (x.get("step") or -1, x.get("date") or "", x["id"]),
                    )
                    for r in results
                ]
            partitions = {}
            for r in results:
                partition = (
                    r["case_id"] if allow_profiles else r["case_id"] + ":" + r["evaluation_id"]
                )
                partitions.setdefault(partition, []).append(r)
            facets = [
                self.project(cid, i, rows, name) for i, rows in enumerate(partitions.values())
            ]
            for facet in facets:
                if default_policy in facet.get("photometry_policies", {}):
                    facet["default_photometry_policy"] = default_policy
            doc = dict(
                id=cid,
                name=name,
                result_ids=ids,
                allow_profiles=allow_profiles,
                follow_latest=follow_latest,
                created_at=now(),
                mode="results",
            )
            if save:
                self.store.put("comparisons", doc)
                self.store.bump()
            self.persist()
            return dict(id=cid, facets=facets, comparison=doc)

    def project(self, cid, index, rows, name, expand_policies=True):
        first = rows[0]
        case = self.store.get("test_cases", first["case_id"])
        k = first["k"]
        e = dict(
            id=f"{cid}:{index}",
            experiment_id=cid,
            title=name,
            tag=case["label"],
            date=now()[:10],
            kind="scaling",
            family="结果库比较",
            ks=[k],
            default_k=k,
            bands=first["band"],
            models={},
            statistics={},
            groups_data={},
            fullfield=[],
            fullfield_provenance={},
            model_policies={},
            aperture_depths={"all": []},
            coordinates=first["coordinates"],
            image_shape_yx=first["shape"],
            dataset={"id": case["id"], "identity_verified": case["verified"]},
            policy_label="由固定Result引用组成；统计不随预览组改变。不同测试配置在标签中注明。",
            provenance_summary={
                "results": [
                    {x: r.get(x) for x in ("id", "model_id", "checkpoint_id", "source")}
                    for r in rows
                ]
            },
            registry_result_ids=[r["id"] for r in rows],
            arm_result_ids={},
            sampling_warnings=[w for r in rows for w in r.get("sampling_warnings", [])],
        )
        curves = {}
        boxes = {}
        depths = []
        groups = (
            set.intersection(*(set(r["preview"]) for r in rows if r["preview"]))
            if any(r["preview"] for r in rows)
            else set()
        )
        full_seen = set()
        for slot, r in enumerate(rows):
            arm = f"registry_arm_{slot}"
            key = f"k{k}_{arm}"
            model = self.store.get("models", r["model_id"])
            display_model_id = (
                self.store.meta("model_groups", {})
                .get(r["model_id"], {})
                .get("target", r["model_id"])
            )
            record = self.store.db.execute(
                "SELECT model_no,document FROM model_records WHERE model_id=?", (display_model_id,)
            ).fetchone()
            model_no = record["model_no"]
            display_name = json.loads(record["document"]).get("display_name") or model["label"]
            label = (
                f"#{model_no} · "
                + display_name
                + (f" · step {r['step']}" if r["step"] is not None else "")
                + f" · {r['route']} · {r['evaluation_id'][-6:]}"
            )
            preprocessing = metadata(r.get("source", {})).get("inference_preprocessing")
            if r["model_id"] != "coadd" and isinstance(preprocessing, dict):
                sigma_factor = preprocessing.get("normalization_sigma_factor")
                if isinstance(sigma_factor, (int, float)):
                    label += f" · σ×{sigma_factor:g}"
            e["models"][arm] = label
            e["arm_result_ids"][arm] = r["id"]
            curves[key] = {**r["curves"], "model": arm, "k": k}
            if r["boxes"]:
                boxes[key] = {**r["boxes"], "model": arm, "k": k}
            depths.extend({**d, "model": arm, "k": k} for d in r["depths"])
            for d in r["aperture_depths"]:
                e["aperture_depths"]["all"].append({**d, "model": arm, "key": key})
            for gid in sorted(groups, key=int):
                if gid not in r["preview"]:
                    continue
                p = r["preview"][gid]
                g = e["groups_data"].setdefault(
                    gid, dict(truth=p["truth"], truth_image=p["truth_image"], panels={})
                )
                # Pairing is guarded by case identity AND exact preview truth coordinates/flux.
                if g["truth"] and p["truth"]:
                    if read_json(self.catalog.locate(g["truth"])).get("truth") != read_json(
                        self.catalog.locate(p["truth"])
                    ).get("truth"):
                        raise ValueError("Preview truth differs; incompatible results")
                panel = copy.deepcopy(p["panel"])
                payload = read_json(self.catalog.locate(panel["metadata"]))
                panel.update(
                    model=arm,
                    k=k,
                    metadata=self.json({**payload, "model": arm, "k": k, "key": key}),
                )
                if not panel.get("segmentation"):
                    from astro_viewer.segmentation import hsc_recipe

                    panel["segmentation_available"] = hsc_recipe(r["source"]) is not None
                g["panels"][key] = panel
            for f in r["fullfield"]:
                if f["resource"] not in full_seen:
                    e["fullfield"].append({**f, "name": label + " / " + f["name"]})
                    full_seen.add(f["resource"])
        common = dict(
            evaluation_groups=first["groups"],
            truth_sources=first["truth_sources"],
            magnitude_range=[
                min(v["rows"][0]["mag_min"] for v in curves.values()),
                max(v["rows"][-1]["mag_max"] for v in curves.values()),
            ],
        )
        # Gains are relative to the selected coadd, not an unrelated baseline from an old card.
        coadds = [r for r in rows if r["model_id"] == "coadd"]
        reference = coadds[0] if len(coadds) == 1 else None
        for d in depths:
            baseline = (
                next(
                    (
                        x.get("absolute_depth")
                        for x in reference["depths"]
                        if x["metric"] == d["metric"]
                    ),
                    None,
                )
                if reference
                else None
            )
            d["coadd_depth"] = baseline
            d["gain"] = (
                d["absolute_depth"] - baseline
                if baseline is not None and d.get("absolute_depth") is not None
                else None
            )
        e["statistics"]["all"] = {
            "curves": self.json(dict(series=curves, **common)),
            "forced_boxplots": self.json(dict(series=boxes, **common)),
            "summary": self.json(dict(rows=depths, **common)),
        }
        e["groups"] = [int(g) for g in e["groups_data"]]
        e["group_bands"] = {g: first["band"][0] for g in e["groups_data"]}
        if reference:
            e["aperture_depth_reference_model"] = f"registry_arm_{rows.index(reference)}"
        e["registry_missing_images"] = [r["label"] for r in rows if not r["preview"]]
        if expand_policies and all(r.get("photometry_policy_results") for r in rows):
            from .photometry import POLICY_LABELS

            e["default_photometry_policy"] = "linear_after"
            e["photometry_policies"] = {}
            for policy, label in POLICY_LABELS.items():
                members = [
                    self.store.get("results", r["photometry_policy_results"][policy]) for r in rows
                ]
                variant = self.project(cid, index, members, name, expand_policies=False)
                e["photometry_policies"][policy] = dict(
                    label=label,
                    forced_boxplots=variant["statistics"]["all"]["forced_boxplots"],
                    groups_data=variant["groups_data"],
                )
        return e

    def suggestions(self, ids):
        return self.suggestion_options(ids)["result_ids"]

    def suggestion_options(self, ids):
        with self.lock:
            chosen = [self.store.get("results", x) for x in ids]
            available = self.store.all("results")
            recommended = current_recommendations(chosen, available)
            keys = {(r["case_id"], r["evaluation_id"]) for r in chosen if r["verified"]}
            baselines = [
                r
                for r in available
                if r["verified"]
                and eligible(r)
                and (r["case_id"], r["evaluation_id"]) in keys
                and (
                    (r["model_id"] == "coadd" and (not recommended or r["id"] in recommended))
                    or "asteris" in self.store.get("models", r["model_id"])["label"].lower()
                )
                and r["id"] not in ids
            ]
            baselines = deduplicate_coadd_options(baselines, chosen, recommended)
            details = self.workspace.models()
            upstream = []
            seen = set()
            fields = ("case_id", "evaluation_id", "k", "route", "scope")
            for result in chosen:
                model_id = (
                    self.store.meta("model_groups", {})
                    .get(result["model_id"], {})
                    .get("target", result["model_id"])
                )
                info = details[model_id]
                if info["training_type"] != "finetune":
                    continue
                key = (model_id, *(result.get(f) for f in fields))
                if key in seen:
                    continue
                seen.add(key)
                parent = info["parent_model_id"]
                checkpoint = info["parent_checkpoint_id"]
                matches = [
                    r["id"]
                    for r in available
                    if result["verified"]
                    and parent
                    and checkpoint
                    and r["model_id"] == parent
                    and r["checkpoint_id"] == checkpoint
                    and r["verified"]
                    and eligible(r)
                    and all(r.get(f) == result.get(f) for f in fields)
                ]
                status = (
                    "ready"
                    if matches
                    else (
                        "unverified_result"
                        if not result["verified"]
                        else (
                            "unresolved_parent"
                            if not parent
                            else "unresolved_checkpoint" if not checkpoint else "missing_evaluation"
                        )
                    )
                )
                upstream.append(
                    dict(
                        model_id=model_id,
                        model_no=info["model_no"],
                        parent_model_id=parent,
                        parent_model_no=info["parent_model_no"],
                        parent_step=info["parent_step"],
                        parent_checkpoint_id=checkpoint,
                        parent_evidence=info["parent_evidence"],
                        case_id=result["case_id"],
                        evaluation_id=result["evaluation_id"],
                        k=result["k"],
                        route=result["route"],
                        status=status,
                        result_ids=matches,
                    )
                )
            # Several branches can share exactly the same upstream evaluation.
            # Keep one option with all referring branches, not duplicate buttons.
            grouped = {}
            for option in upstream:
                key = (
                    tuple(sorted(option["result_ids"]))
                    if option["status"] == "ready"
                    else (
                        option["model_id"],
                        option["case_id"],
                        option["evaluation_id"],
                        option["k"],
                        option["route"],
                    )
                )
                group = grouped.setdefault(key, dict(option, model_nos=[], model_ids=[]))
                if option["model_id"] not in group["model_ids"]:
                    group["model_ids"].append(option["model_id"])
                    group["model_nos"].append(option["model_no"])
            upstream = list(grouped.values())
            return dict(
                baseline_ids=baselines,
                upstream=upstream,
                result_ids=list(
                    dict.fromkeys(
                        baselines
                        + [rid for u in upstream for rid in u["result_ids"] if rid not in ids]
                    )
                ),
            )
