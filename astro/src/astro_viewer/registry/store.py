"""Small relational result index. Scientific arrays remain in their source runs."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from threading import RLock

from astro_viewer.catalog import digest

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS model_navigation(model_id TEXT PRIMARY KEY REFERENCES models(id),
 added_seq INTEGER NOT NULL UNIQUE, added_at TEXT, added_source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS model_records(model_no INTEGER PRIMARY KEY AUTOINCREMENT,
 model_id TEXT NOT NULL UNIQUE REFERENCES models(id), document TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS checkpoints(id TEXT PRIMARY KEY,
 model_id TEXT NOT NULL REFERENCES models(id), step INTEGER,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS test_cases(id TEXT PRIMARY KEY,
 dataset_id TEXT NOT NULL REFERENCES datasets(id),
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, kind TEXT NOT NULL,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY,
 model_id TEXT NOT NULL REFERENCES models(id), checkpoint_id TEXT REFERENCES checkpoints(id),
 case_id TEXT NOT NULL REFERENCES test_cases(id),
 inference_id TEXT NOT NULL REFERENCES profiles(id),
 evaluation_id TEXT NOT NULL REFERENCES profiles(id),
 document TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS results_model ON results(model_id,checkpoint_id);
CREATE INDEX IF NOT EXISTS results_case ON results(case_id,evaluation_id);
CREATE TABLE IF NOT EXISTS origins(result_id TEXT NOT NULL REFERENCES results(id),
 source TEXT NOT NULL,
 document TEXT NOT NULL,
 PRIMARY KEY(result_id,source));
CREATE TABLE IF NOT EXISTS field_results(id TEXT PRIMARY KEY,
 model_id TEXT NOT NULL REFERENCES models(id),
 checkpoint_id TEXT REFERENCES checkpoints(id),
 case_id TEXT NOT NULL REFERENCES test_cases(id),
 inference_id TEXT NOT NULL REFERENCES profiles(id), document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comparisons(id TEXT PRIMARY KEY,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS registrations(id TEXT PRIMARY KEY, version INTEGER NOT NULL,
 document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candidates(registration_id TEXT NOT NULL REFERENCES registrations(id),
 source TEXT NOT NULL,
 fingerprint TEXT NOT NULL,
 document TEXT NOT NULL,
 PRIMARY KEY(registration_id,source));
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
 idempotency_key TEXT NOT NULL UNIQUE, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS report_revisions(report_id TEXT NOT NULL REFERENCES reports(id),
 revision INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(report_id,revision));
CREATE TABLE IF NOT EXISTS report_targets(report_id TEXT NOT NULL, revision INTEGER NOT NULL,
 checkpoint_id TEXT NOT NULL REFERENCES checkpoints(id), role TEXT NOT NULL,
 PRIMARY KEY(report_id,revision,checkpoint_id),
 FOREIGN KEY(report_id,revision) REFERENCES report_revisions(report_id,revision));
CREATE INDEX IF NOT EXISTS report_checkpoint ON report_targets(checkpoint_id);
"""
TABLES = {
    "models",
    "checkpoints",
    "datasets",
    "test_cases",
    "profiles",
    "results",
    "field_results",
    "comparisons",
}


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('revision','0')")
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('schema','1')")
        if self.meta("schema") != 1:
            raise ValueError("Unsupported registry schema")
        self._backfill_model_navigation()
        self.db.execute(
            "INSERT OR IGNORE INTO model_records(model_no,model_id) "
            "SELECT added_seq,model_id FROM model_navigation"
        )
        self.db.commit()

    def _backfill_model_navigation(self):
        """Freeze legacy insertion order once; never substitute training dates for addition."""
        dates = {}
        for row in self.db.execute("SELECT document FROM registrations"):
            registration = json.loads(row[0])
            if registration.get("registered_at"):
                identifier = registration["model_id"]
                dates[identifier] = min(
                    dates.get(identifier, registration["registered_at"]),
                    registration["registered_at"],
                )
        rows = self.db.execute(
            "SELECT m.id FROM models m LEFT JOIN model_navigation n ON m.id=n.model_id "
            "WHERE n.model_id IS NULL ORDER BY m.rowid"
        ).fetchall()
        for row in rows:
            self._add_model_navigation(row[0], dates.get(row[0]), "legacy_registry_order")

    def _add_model_navigation(self, identifier, added_at, source):
        # Preserve legacy numbers before allocating. AUTOINCREMENT never recycles a number.
        self.db.execute(
            "INSERT OR IGNORE INTO model_records(model_no,model_id) "
            "SELECT added_seq,model_id FROM model_navigation"
        )
        self.db.execute("INSERT OR IGNORE INTO model_records(model_id) VALUES(?)", (identifier,))
        self.db.execute(
            "INSERT OR IGNORE INTO model_navigation(model_id, added_seq, added_at, added_source) "
            "VALUES(?,(SELECT model_no FROM model_records WHERE model_id=?),?,?)",
            (identifier, identifier, added_at, source),
        )

    def model_navigation(self):
        return {
            row["model_id"]: dict(row)
            for row in self.db.execute("SELECT * FROM model_navigation ORDER BY added_seq")
        }

    def meta(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, encoded(value)))

    def bump(self):
        self.set_meta("revision", self.meta("revision") + 1)

    def get(self, table, identifier):
        if table not in TABLES:
            raise ValueError("Unknown entity type")
        row = self.db.execute(f"SELECT document FROM {table} WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise KeyError(identifier)
        return json.loads(row[0])

    def all(self, table):
        if table not in TABLES:
            raise ValueError("Unknown entity type")
        return [
            json.loads(r[0]) for r in self.db.execute(f"SELECT document FROM {table} ORDER BY id")
        ]

    def put(self, table, doc):
        if table not in TABLES:
            raise ValueError("Unknown entity type")
        columns = {
            "checkpoints": ("model_id", "step"),
            "test_cases": ("dataset_id",),
            "profiles": ("kind",),
            "field_results": ("model_id", "checkpoint_id", "case_id", "inference_id"),
            "results": ("model_id", "checkpoint_id", "case_id", "inference_id", "evaluation_id"),
        }.get(table, ())
        values = [doc["id"], *(doc.get(c) for c in columns), encoded(doc)]
        names = ["id", *columns, "document"]
        old = self.db.execute(f"SELECT document FROM {table} WHERE id=?", (doc["id"],)).fetchone()
        if old and any(json.loads(old[0]).get(c) != doc.get(c) for c in columns):
            raise ValueError("Immutable identity collision: " + doc["id"])
        if old and old[0] == values[-1]:
            return False
        self.db.execute(
            f"INSERT INTO {table} ({','.join(names)}) "
            f"VALUES({','.join('?' for _ in names)}) "
            "ON CONFLICT(id) DO UPDATE SET document=excluded.document",
            values,
        )
        if table == "models" and not old:
            self._add_model_navigation(
                doc["id"], datetime.now(timezone.utc).isoformat(), "first_insert"
            )
        return True

    def backup(self, path):
        with self.lock, sqlite3.connect(path) as target:
            self.db.backup(target)


def identity(kind, value):
    return kind + ":" + digest(value)
