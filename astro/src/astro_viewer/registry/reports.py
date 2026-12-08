"""Versioned checkpoint reports; arbitrary diagnostics do not become standard metrics."""

from datetime import datetime, timezone
import re
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from astro_viewer.catalog import contained, file_hash
from .ingest import resolve_run
from .store import encoded

MIMES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/plain",
}


def text(value, name, limit=200, empty=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"Invalid {name}")
    value = value.strip()
    if not value and not empty:
        raise ValueError(f"Missing {name}")
    return value


class Reports:
    def __init__(self, registry):
        self.registry = registry
        self.store = registry.store

    def target(self, item):
        if item.get("checkpoint_id"):
            ckpt = self.store.get("checkpoints", item["checkpoint_id"])
        else:
            number = int(item["model_no"])
            row = self.store.db.execute(
                "SELECT model_id FROM model_records WHERE model_no=?", (number,)
            ).fetchone()
            if not row:
                raise ValueError("Unknown model number")
            aliases = self.store.meta("model_groups", {})

            def canonical(mid):
                return aliases.get(mid, {}).get("target", mid)

            matches = [
                c
                for c in self.store.all("checkpoints")
                if canonical(c["model_id"]) == canonical(row[0])
                and c.get("step") == int(item["step"])
                and (not item.get("weights_sha256") or c.get("weights") == item["weights_sha256"])
            ]
            if len(matches) != 1:
                raise ValueError(
                    "Checkpoint missing or ambiguous; provide exact checkpoint_id/weights_sha256"
                )
            ckpt = matches[0]
        if item.get("weights_sha256") and item["weights_sha256"] != ckpt.get("weights"):
            raise ValueError("Checkpoint weights SHA256 mismatch")
        role = item.get("role", "primary")
        if role not in ("primary", "control"):
            raise ValueError("Target role must be primary or control")
        return {"checkpoint_id": ckpt["id"], "role": role}

    def asset(self, item, source, previous=None):
        aid = text(item["id"], "asset id", 80)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", aid):
            raise ValueError("Invalid asset id")
        result = dict(
            id=aid,
            label=text(item.get("label", aid), "asset label"),
            kind=item["kind"],
            primary=bool(item.get("primary", False)),
        )
        if result["kind"] == "external":
            url = text(item["url"], "URL", 4096)
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("External reports require an HTTP(S) URL without credentials")
            return result | {"url": url}
        if result["kind"] != "run_artifact":
            raise ValueError("Unknown report asset kind")
        run_id = item.get("run_id") or source.get("run_id")
        relative = text(item["relative"], "artifact relative path", 1024)
        if not relative.startswith("artifacts/"):
            raise ValueError("Report must be inside run artifacts")
        path = contained(resolve_run(self.registry.catalog, run_id), relative)
        mime = MIMES.get(path.suffix.lower())
        sha = item.get("sha256", "")
        if not mime or not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError("Unsupported report file or missing SHA256")
        st = path.stat()
        if not path.is_file():
            raise ValueError("Report asset is not a file")
        result.update(
            run_id=run_id,
            relative=relative,
            sha256=sha,
            mime=mime,
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
        )
        # Editing metadata does not rehash unchanged immutable assets.
        if not previous or any(
            result.get(k) != previous.get(k)
            for k in ("run_id", "relative", "sha256", "size", "mtime_ns")
        ):
            if file_hash(path) != sha:
                raise ValueError("Report asset SHA256 mismatch")
        return result

    def clean(self, spec, previous=None):
        if spec.get("schema") != "astro-viewer.report.v1":
            raise ValueError("Expected astro-viewer.report.v1")
        source = spec.get("source", {})
        if not isinstance(source, dict):
            raise ValueError("Source must be an object")
        targets = [self.target(t) for t in spec.get("targets", [])]
        if not 1 <= len(targets) <= 32 or len({t["checkpoint_id"] for t in targets}) != len(
            targets
        ):
            raise ValueError("Provide 1–32 distinct checkpoint targets")
        tags = spec.get("tags", [])
        if not isinstance(tags, list) or len(tags) > 20:
            raise ValueError("Provide at most 20 tags")
        old = {a["id"]: a for a in (previous or {}).get("assets", [])}
        assets = [self.asset(a, source, old.get(a["id"])) for a in spec.get("assets", [])]
        if not 1 <= len(assets) <= 50 or len({a["id"] for a in assets}) != len(assets):
            raise ValueError("Provide 1–50 distinct assets")
        if sum(a["primary"] for a in assets) != 1:
            raise ValueError("Choose exactly one primary report asset")
        metadata = spec.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("Metadata must be an object")
        return dict(
            schema=spec["schema"],
            title=text(spec["title"], "title"),
            description=text(spec.get("description", ""), "description", 4000, True),
            tags=list(dict.fromkeys(text(t, "tag", 48) for t in tags)),
            targets=targets,
            source=source,
            assets=assets,
            metadata=metadata,
        )

    def _document(self, identifier, revision=None):
        import json

        head = self.store.db.execute("SELECT * FROM reports WHERE id=?", (identifier,)).fetchone()
        if not head:
            raise KeyError("Unknown report")
        revision = int(revision or head["revision"])
        row = self.store.db.execute(
            "SELECT document FROM report_revisions WHERE report_id=? AND revision=?",
            (identifier, revision),
        ).fetchone()
        if not row:
            raise KeyError("Unknown report revision")
        return json.loads(row[0]) | dict(
            id=identifier, revision=revision, archived=bool(head["archived"])
        )

    def _write(self, identifier, revision, doc):
        doc = doc | {"updated_at": datetime.now(timezone.utc).isoformat()}
        self.store.db.execute(
            "INSERT INTO report_revisions VALUES(?,?,?)", (identifier, revision, encoded(doc))
        )
        self.store.db.executemany(
            "INSERT INTO report_targets VALUES(?,?,?,?)",
            [(identifier, revision, t["checkpoint_id"], t["role"]) for t in doc["targets"]],
        )
        self.store.db.execute("UPDATE reports SET revision=? WHERE id=?", (revision, identifier))
        self.store.bump()
        self.store.set_meta("report_revision", self.store.meta("report_revision", 0) + 1)

    def register(self, spec, dry_run=False):
        with self.registry.lock, self.store.db:
            key = text(spec.get("idempotency_key"), "idempotency key", 300)
            row = self.store.db.execute(
                "SELECT id FROM reports WHERE idempotency_key=?", (key,)
            ).fetchone()
            old = self._document(row[0]) if row else None
            doc = self.clean(spec, old)
            if old:
                if any(doc[k] != old.get(k) for k in doc):
                    raise ValueError(
                        "Idempotency key has different content; publish an explicit revision"
                    )
                return self.detail(row[0]) | {"unchanged": True}
            if dry_run:
                return doc | {"dry_run": True}
            identifier = "report:" + uuid4().hex
            self.store.db.execute(
                "INSERT INTO reports(id,revision,idempotency_key) VALUES(?,1,?)", (identifier, key)
            )
            self._write(identifier, 1, doc)
            return self.detail(identifier)

    def update(self, data):
        with self.registry.lock, self.store.db:
            old = self._document(data["id"])
            if old["revision"] != data["expected_revision"]:
                raise ValueError("Report revision conflict; refresh before editing")
            changes = data.get("changes", {})
            if not isinstance(changes, dict) or set(changes) - {
                "title",
                "description",
                "tags",
                "targets",
                "assets",
                "metadata",
                "source",
            }:
                raise ValueError("Unknown report update field")
            doc = self.clean(old | changes, old)
            if all(doc[k] == old.get(k) for k in doc):
                return self.detail(old["id"]) | {"unchanged": True}
            self._write(old["id"], old["revision"] + 1, doc)
            return self.detail(old["id"])

    def archive(self, data, archived):
        with self.registry.lock, self.store.db:
            old = self._document(data["id"])
            if old["revision"] != data["expected_revision"]:
                raise ValueError("Report revision conflict; refresh before editing")
            if old["archived"] != archived:
                self._write(
                    old["id"],
                    old["revision"] + 1,
                    {k: v for k, v in old.items() if k not in ("id", "revision", "archived")},
                )
                self.store.db.execute(
                    "UPDATE reports SET archived=? WHERE id=?", (int(archived), old["id"])
                )
            return self.detail(old["id"])

    def detail(self, identifier, revision=None):
        with self.registry.lock:
            doc = self._document(identifier, revision)
            aliases = self.store.meta("model_groups", {})
            numbers = {
                r["model_id"]: r["model_no"]
                for r in self.store.db.execute("SELECT * FROM model_records")
            }
            targets = []
            for t in doc["targets"]:
                c = self.store.get("checkpoints", t["checkpoint_id"])
                model = aliases.get(c["model_id"], {}).get("target", c["model_id"])
                targets.append(
                    t
                    | dict(
                        model_id=model,
                        model_no=numbers[model],
                        step=c.get("step"),
                        weights_sha256=c.get("weights"),
                    )
                )
            assets = []
            for a in doc["assets"]:
                href = a.get("url") or "/api/report-asset?" + urlencode(
                    dict(report_id=identifier, revision=doc["revision"], asset_id=a["id"])
                )
                assets.append(a | {"href": href})
            versions = [
                r[0]
                for r in self.store.db.execute(
                    "SELECT revision FROM report_revisions WHERE report_id=? "
                    "ORDER BY revision DESC",
                    (identifier,),
                )
            ]
            return doc | dict(targets=targets, assets=assets, versions=versions)

    def counts(self):
        rows = self.store.db.execute(
            "SELECT t.checkpoint_id,count(*) FROM report_targets t JOIN reports r ON "
            "t.report_id=r.id AND t.revision=r.revision WHERE r.archived=0 GROUP BY t.checkpoint_id"
        )
        return dict(rows)

    def listing(self, query):
        with self.registry.lock:
            docs = [
                self.detail(r[0])
                for r in self.store.db.execute("SELECT id FROM reports ORDER BY rowid DESC")
            ]
            term = query.get("q", "").casefold()
            docs = [
                d
                for d in docs
                if (query.get("archived") == "true" or not d["archived"])
                and (
                    not query.get("checkpoint_id")
                    or any(t["checkpoint_id"] == query["checkpoint_id"] for t in d["targets"])
                )
                and (
                    not query.get("model_id")
                    or any(t["model_id"] == query["model_id"] for t in d["targets"])
                )
                and term
                in (d["title"] + " " + d["description"] + " " + " ".join(d["tags"])).casefold()
            ]
            offset, limit = max(0, int(query.get("offset", 0))), min(
                100, max(1, int(query.get("limit", 50)))
            )
            return {"items": docs[offset : offset + limit], "total": len(docs)}

    def locate(self, identifier, revision, asset_id):
        with self.registry.lock:
            doc = self._document(identifier, revision)
            asset = next((a for a in doc["assets"] if a["id"] == asset_id), None)
            if not asset or asset["kind"] != "run_artifact":
                raise ValueError("Not a registered local report asset")
            path = contained(resolve_run(self.registry.catalog, asset["run_id"]), asset["relative"])
            st = path.stat()
            if (st.st_size, st.st_mtime_ns) != (asset["size"], asset["mtime_ns"]):
                raise ValueError("Report asset changed since registration; publish a new revision")
            return path, asset
