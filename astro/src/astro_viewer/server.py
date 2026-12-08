"""Local, read-only artifact gateway; writable bookmarks belong to this service run."""

import argparse
import io
import json
import mimetypes
import os
import re
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .catalog import Catalog, LegacyScalingAdapter, contained, digest, read_json
from .images import ImageStore, image_metadata
from .sampling import annotate_entry
from .training import ReviewConflict, TrainingReview
from .registry.workspace import WorkspaceConflict


class Application:
    def __init__(self, catalog, web, state, registry_seed=None, paired_photometry=None, legacy_web=None):
        self.catalog = catalog
        self.web = Path(web)
        self.legacy_web = Path(legacy_web) if legacy_web else None
        self.state = Path(state)
        self.state.mkdir(parents=True, exist_ok=True)
        self.images = ImageStore(catalog)
        self.lock = threading.RLock()
        self.experiments = {
            item["id"]: annotate_entry(item, catalog) for item in catalog.document["experiments"]
        }
        self.registry = None
        if registry_seed and not (self.state / "registry.sqlite").exists():
            import sqlite3

            seed = Path(registry_seed)
            with (
                sqlite3.connect(seed / "registry.sqlite") as source,
                sqlite3.connect(self.state / "registry.sqlite") as target,
            ):
                source.backup(target)
            shutil.copytree(seed / "generated", self.state / "generated", dirs_exist_ok=True)
        if (self.state / "registry.sqlite").exists():
            from .registry import Registry

            self.registry = Registry(catalog, self.state)
            self.registry.workspace.migrate_bookmarks()
        # Second pass resolves relocated manifests by hashes found in other provenances.
        self.experiments = {
            key: annotate_entry(item, catalog) for key, item in self.experiments.items()
        }
        self.training = TrainingReview(catalog, self.state)
        from .segmentation import PreviewSegmentation

        self.segmentation = PreviewSegmentation(self.registry) if self.registry else None
        self.paired_photometry = None
        if paired_photometry or self.registry:
            from .paired_photometry import PairedPhotometry

            self.paired_photometry = PairedPhotometry(paired_photometry, self.state)

    def experiment(self, identifier):
        if identifier in self.experiments:
            entry = self.experiments[identifier]
            return self.segmentation.decorate(entry) if self.segmentation else entry
        if self.registry and identifier.startswith("comparison:"):
            cid, index = identifier.rsplit(":", 1)
            spec = self.registry.store.get("comparisons", cid)
            if spec.get("legacy_id"):
                entry = dict(self.experiments[spec["legacy_id"]], id=identifier, title=spec["name"])
                self.registry.workspace.decorate(entry, spec)
                return self.segmentation.decorate(entry)
            return self.registry.workspace.open(cid)["facets"][int(index)]
        raise KeyError(identifier)

    def json_resource(self, identifier):
        path = self.catalog.locate(identifier)
        if path.suffix != ".json":
            raise ValueError("Expected a JSON resource")
        return read_json(path)

    def raw_list(self, root, relative):
        if root not in self.catalog.document.get("raw_roots", []):
            raise ValueError("Root is not registered for browsing")
        path = contained(self.catalog.roots[root], relative)
        if not path.is_dir():
            raise ValueError("Expected a directory")
        entries = []
        for child in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name)):
            if child.name.startswith(".") or (
                not child.is_dir()
                and not child.name.lower().endswith(
                    (".fits", ".fits.fz", ".fit", ".tif", ".tiff", ".json")
                )
            ):
                continue
            if not child.resolve().is_relative_to(Path(self.catalog.roots[root]).resolve()):
                continue
            entries.append(
                {
                    "name": child.name,
                    "directory": child.is_dir(),
                    "relative": str(child.relative_to(self.catalog.roots[root])),
                    "bytes": child.stat().st_size if child.is_file() else None,
                    "viewable": child.name.lower().endswith((".fits", ".fits.fz", ".fit")),
                }
            )
        return {
            "root": root,
            "relative": relative,
            "entries": entries[:2000],
            "total": len(entries),
        }

    def register_raw(self, root, relative):
        if root not in self.catalog.document.get("raw_roots", []):
            raise ValueError("Unregistered raw root")
        if not relative.lower().endswith((".fits", ".fits.fz", ".fit")):
            raise ValueError("v0.1 raw image inspection supports FITS")
        with self.lock:
            resource = self.catalog.add(root, relative, format="fits")
            # Only index changes are persisted, never image data.
            target = self.state / "raw-resources.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(
                    {
                        key: item
                        for key, item in self.catalog.resources.items()
                        if item["root"] in self.catalog.document.get("raw_roots", [])
                    }
                )
            )
            temporary.replace(target)
        return {"resource": resource, "metadata": image_metadata(self.catalog, resource)}

    def run_info(self, identifier):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", identifier):
            raise ValueError("Invalid run ID")
        # Resolve against the configured run layout. The UI never depends on this layout.
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})_", identifier)
        if not match:
            raise ValueError("Unsupported run ID")
        year, month, day = match.groups()
        root = self.catalog.roots.get("runs", "/data/zc/run")
        path = contained(root, f"{year}/{year}-{month}/{year}-{month}-{day}/{identifier}")
        if not path.is_dir():
            raise FileNotFoundError(identifier)
        records = {"id": identifier, "path": str(path), "status": "unknown"}
        for name in ("status.txt", "meta.json", "metadata.json"):
            source = path / name
            if source.is_file():
                records[name] = source.read_text()[:30000]
                if name == "status.txt":
                    records["status"] = records[name].strip()
        log = path / "log.txt"
        if log.is_file():
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 16000))
                records["log_tail"] = stream.read().decode(errors="replace")
        records["note"] = (
            "Run metadata/log snapshot; a status file alone is not proof of live training."
        )
        return records


def handler(application):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def respond(
            self, body, content_type="application/json", status=200, cache="no-cache", etag=None
        ):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
            if etag and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            if etag:
                self.send_header("ETag", etag)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                self.get()
            except (ValueError, KeyError, FileNotFoundError, IndexError) as error:
                self.respond({"error": str(error)}, status=404)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def report_asset(self, query):
            from urllib.parse import quote
            import re

            source, asset = application.registry.reports.locate(
                query["report_id"], int(query["revision"]), query["asset_id"]
            )
            size = source.stat().st_size
            etag = '"' + asset["sha256"] + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            requested = self.headers.get("Range")
            if self.headers.get("If-Range") not in (None, etag):
                requested = None
            start, end = 0, size - 1
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                valid = bool(match and any(match.groups()) and size)
                if valid:
                    first, last = match.groups()
                    if first:
                        start, end = int(first), min(int(last), size - 1) if last else size - 1
                    else:
                        start = max(0, size - int(last))
                    valid = 0 <= start <= end < size
                if not valid:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if requested else 200)
            self.send_header("Content-Type", asset["mime"])
            self.send_header("Content-Length", str(max(0, end - start + 1)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "private, max-age=31536000, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            inline = asset["mime"] == "application/pdf" or asset["mime"].startswith("image/")
            mode = "inline" if inline and query.get("download") != "true" else "attachment"
            self.send_header(
                "Content-Disposition", mode + "; filename*=UTF-8''" + quote(source.name)
            )
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with source.open("rb") as stream:
                stream.seek(start)
                left = max(0, end - start + 1)
                while left:
                    block = stream.read(min(left, 1024 * 1024))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)

        def get(self):
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            path = url.path
            if path == "/api/health":
                return self.respond(
                    {
                        "version": __version__,
                        "run_id": os.environ.get("RUN_ID"),
                        "experiments": len(application.experiments),
                        "resources": len(application.catalog.resources),
                        "cache": {
                            "bytes": application.images.used,
                            "hits": application.images.hits,
                            "misses": application.images.misses,
                        },
                    }
                )
            if path == "/api/catalog":
                return self.respond(
                    {
                        "version": __version__,
                        "experiments": [
                            {
                                key: item.get(key)
                                for key in (
                                    "id",
                                    "title",
                                    "tag",
                                    "date",
                                    "family",
                                    "kind",
                                    "dataset",
                                    "ks",
                                    "models",
                                    "bands",
                                    "image_shape_yx",
                                    "sampling_warnings",
                                )
                            }
                            for item in application.experiments.values()
                        ],
                        "raw_roots": application.catalog.document.get("raw_roots", []),
                        "default_experiment": application.catalog.document.get(
                            "default_experiment"
                        ),
                    }
                )
            if path == "/api/training/datasets":
                return self.respond(application.training.overview())
            if path == "/api/training/samples":
                return self.respond(
                    application.training.samples(
                        query["dataset"],
                        band=query.get("band", ""),
                        query=query.get("q", ""),
                        status=query.get("status", "all"),
                        offset=query.get("offset", 0),
                    )
                )
            if path == "/api/training/view":
                return self.respond(
                    application.training.view(
                        query["dataset"],
                        query["sample"],
                        query.get("frame", 0),
                        full=query.get("full") == "true",
                    )
                )
            if path == "/api/training/export":
                return self.respond(application.training.export(query.get("dataset")))
            if path == "/api/experiment":
                return self.respond(application.experiment(query["id"]))
            if path == "/api/paired-photometry":
                return self.respond(
                    application.paired_photometry.project(
                        application.experiment(query["experiment"]),
                        application.registry,
                        int(query["k"]),
                        query.get("band", "all"),
                    )
                    if application.paired_photometry
                    else {"cohorts": []}
                )
            if path == "/api/registry/overview":
                if not application.registry:
                    return self.respond({"enabled": False})
                return self.respond(application.registry.overview())
            if not application.registry:
                if path == "/api/comparisons":
                    return self.respond([])
                if path.startswith("/api/registry/") or path in (
                    "/api/report-asset",
                    "/api/comparisons/open",
                ):
                    raise ValueError("Registry is not enabled")
            if path == "/api/registry/reports":
                return self.respond(application.registry.reports.listing(query))
            if path == "/api/registry/reports/detail":
                return self.respond(
                    application.registry.reports.detail(query["id"], query.get("revision"))
                )
            if path == "/api/report-asset":
                return self.report_asset(query)
            if path == "/api/registry/result":
                return self.respond(application.registry.result(query["id"]))
            if path == "/api/registry/comparison":
                return self.respond(application.registry.store.get("comparisons", query["id"]))
            if path == "/api/comparisons":
                return self.respond(application.registry.workspace.list_comparisons())
            if path == "/api/comparisons/open":
                return self.respond(application.registry.workspace.open(query["id"]))
            if path == "/api/json":
                return self.respond(
                    application.json_resource(query["id"]),
                    etag='"' + query["id"] + '"',
                    cache="private, max-age=31536000, immutable",
                )
            if path == "/api/image-info":
                return self.respond(image_metadata(application.catalog, query["id"]))
            if path == "/api/segmentation":
                if not application.segmentation:
                    raise ValueError("Registry is not enabled")
                return self.respond(application.segmentation.get(query["image"]))
            if path == "/api/pixel":
                return self.respond(
                    application.images.pixel(
                        query["id"],
                        int(query["x"]),
                        int(query["y"]),
                        int(query.get("hdu", 0)),
                        int(query.get("plane", 0)),
                    )
                )
            if path == "/api/raw":
                return self.respond(application.raw_list(query["root"], query.get("path", "")))
            if path == "/api/run":
                return self.respond(application.run_info(query["id"]))
            if path == "/api/bookmarks":
                return self.respond(
                    [
                        read_json(item)
                        for item in sorted(application.state.glob("comparison-*.json"))
                    ]
                )
            if path == "/api/download":
                resource = application.catalog.resources[query["id"]]
                if resource.get("format") == "training-tiff":
                    from astropy.io import fits

                    def snapshot(read, shape, header):
                        return read((slice(0, shape[0]), slice(0, shape[1]))).copy()

                    array = application.images._read(query["id"], 0, 0, snapshot)
                    hdu = fits.PrimaryHDU(array)
                    hdu.header["SRCFRAME"] = (
                        resource["frame"] if resource["frame"] is not None else -1
                    )
                    hdu.header["SRCX"] = resource["bbox_xywh"][0]
                    hdu.header["SRCY"] = resource["bbox_xywh"][1]
                    hdu.header["SRCOPER"] = resource["operation"]
                    hdu.header["HISTORY"] = (
                        "Original TIFF units; no centering, clipping or injection."
                    )
                    content = io.BytesIO()
                    hdu.writeto(content)
                    return self.respond(content.getvalue(), "application/fits")
                source = application.catalog.locate(query["id"])
                self.send_response(200)
                self.send_header("Content-Length", str(source.stat().st_size))
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="' + source.name.replace('"', "") + '"',
                )
                self.end_headers()
                with source.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        self.wfile.write(block)
                return
            if path.startswith("/scaling/"):
                source = contained(
                    application.catalog.roots["legacy"], path.removeprefix("/scaling/")
                )
            elif path.startswith("/fullmock/"):
                source = contained(
                    application.catalog.roots["fullmock"], path.removeprefix("/fullmock/")
                )
            elif path == "/shared/science.js":
                source = contained(application.web, 'shared/science.js')
            else:
                source = contained(application.web, path.lstrip("/") or "index.html")
                # Legacy attachments are data, not the canonical UI code. Never
                # serve an old index or old JS bundle in place of this release.
                if not source.exists() and application.legacy_web and path.startswith((
                        '/sam-archive/', '/sam-config/', '/sam-instances/')):
                    source = contained(application.legacy_web, path.lstrip('/'))
            if source.is_dir():
                source /= "index.html"
            return self.respond(
                source.read_bytes(),
                mimetypes.guess_type(source.name)[0] or "application/octet-stream",
            )

        def do_POST(self):
            started = False
            try:
                # Bind localhost; reject cross-site writes, even on otherwise reachable tunnels.
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    return self.respond({"error": "Cross-origin writes disabled"}, status=403)
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 128 * 1024:
                    raise ValueError("Invalid request size")
                data = json.loads(self.rfile.read(size))
                if self.path == "/api/training/mark":
                    return self.respond(application.training.annotate(data))
                registry = application.registry
                if not registry and self.path.startswith(
                    ("/api/registry/", "/api/comparisons/", "/api/models/")
                ):
                    raise ValueError("Registry is not enabled")
                if self.path == "/api/comparisons/save":
                    return self.respond(registry.workspace.save(data))
                if self.path == "/api/models/rename":
                    return self.respond(
                        registry.workspace.rename_model(
                            data["model_no"], data["name"], data["expected_revision"]
                        )
                    )
                if self.path == "/api/models/group-continuation":
                    return self.respond(
                        registry.workspace.group_continuation(data["source_no"], data["target_no"])
                    )
                if self.path.startswith("/api/registry/"):
                    if self.path == "/api/registry/reports":
                        return self.respond(
                            registry.reports.register(data["spec"], data.get("dry_run", False))
                        )
                    if self.path == "/api/registry/reports/update":
                        return self.respond(registry.reports.update(data))
                    if self.path in (
                        "/api/registry/reports/archive",
                        "/api/registry/reports/restore",
                    ):
                        return self.respond(
                            registry.reports.archive(data, self.path.endswith("/archive"))
                        )
                    endpoint = self.path.rsplit("/", 1)[-1]
                    if endpoint == "model-tags":
                        return self.respond(
                            registry.tag_model(data["id"], data["tags"], data.get("expected"))
                        )
                    if endpoint == "register":
                        return self.respond(
                            registry.register(
                                data["spec"],
                                data.get("dry_run", False),
                                data.get("expected_version"),
                            )
                        )
                    if endpoint == "bundle":
                        return self.respond(
                            registry.register_bundle(
                                data["run_id"], data["path"], data.get("dry_run", False)
                            )
                        )
                    if endpoint == "pause":
                        return self.respond(
                            registry.pause(data["id"], data["paused"], data["version"])
                        )
                    if endpoint == "refresh":
                        from .registry.ingest import refresh

                        threading.Thread(
                            target=refresh, args=(registry, data.get("id")), daemon=True
                        ).start()
                        return self.respond({"status": "queued"})
                    if endpoint == "suggestions":
                        return self.respond(registry.suggestion_options(data["result_ids"]))
                    if endpoint == "compare":
                        result = registry.compare(
                            data["result_ids"],
                            data.get("name", "比较工作区"),
                            data.get("allow_profiles", False),
                            save=True,
                            follow_latest=data.get("follow_latest", False),
                        )
                        return self.respond(result)
                    raise ValueError("Unknown registry operation")
                elif self.path == "/api/tiles":
                    requests = data["requests"]
                    if not 1 <= len(requests) <= 16:
                        raise ValueError("Batch must contain 1–16 image requests")
                    # Chunked framing allows each image to appear before the last is read/encoded.
                    first = application.images.tile(requests[0])
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-astro-tiles")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    started = True
                    for index, request in enumerate(requests):
                        block = first if index == 0 else application.images.tile(request)
                        self.wfile.write(f"{len(block):X}\r\n".encode() + block + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                elif self.path == "/api/raw-open":
                    return self.respond(application.register_raw(data["root"], data["path"]))
                elif self.path == "/api/bookmarks":
                    for identifier in data["experiments"]:
                        application.experiment(identifier)
                    identifier = digest(data)
                    with application.lock:
                        (application.state / f"comparison-{identifier}.json").write_text(
                            json.dumps(data, ensure_ascii=False, indent=2)
                        )
                    return self.respond({"id": identifier, "comparison": data})
                else:
                    return self.respond({"error": "Unknown endpoint"}, status=404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (ReviewConflict, WorkspaceConflict) as error:
                self.respond({"error": str(error)}, status=409)
            except (ValueError, KeyError, FileNotFoundError, IndexError, TypeError) as error:
                if started:
                    self.close_connection = True
                else:
                    self.respond({"error": str(error)}, status=400)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("index")
    build.add_argument("--config", required=True)
    build.add_argument("--output")
    build.add_argument(
        "--web-build", help="Copy the small UI release beside the index; never images"
    )
    serve = subparsers.add_parser("serve")
    serve.add_argument("--catalog", required=True)
    serve.add_argument("--locations", help="JSON root overrides: resource identity stays unchanged")
    serve.add_argument("--web", default=str(Path(__file__).resolve().parents[2] / "web"))
    serve.add_argument('--legacy-web', help='Read-only root of historical sam-archive/sam-config/sam-instances attachments')
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8770)
    serve.add_argument("--state")
    serve.add_argument("--paired-photometry", help="Frozen native paired aperture boxplot manifest")
    serve.add_argument(
        "--hsc-depth-reference", help="Verified cached HSC coadd aperture calibration"
    )
    serve.add_argument(
        "--registry-seed", help="Copy a registry metadata seed into this service run"
    )
    args = parser.parse_args()
    if args.command == "index":
        config = read_json(args.config)
        catalog = Catalog({"schema": "astro-viewer.catalog.v1", "version": __version__, **config})
        LegacyScalingAdapter(catalog).import_all()
        if args.output:
            output = Path(args.output)
        else:
            output = Path(os.environ.get('VIEWER_DATA_ROOT', '/data/czh23/viewer')) / 'astro/viewer_catalog.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(catalog.document, ensure_ascii=False, indent=2))
        if args.web_build:
            shutil.copytree(args.web_build, output.parent / "web")
        print(
            json.dumps(
                {
                    "catalog": str(output),
                    "experiments": len(catalog.document["experiments"]),
                    "resources": len(catalog.resources),
                    "copied_image_bytes": 0,
                }
            ),
            flush=True,
        )
        return
    catalog = Catalog(read_json(args.catalog))
    if args.locations:
        catalog.roots.update(read_json(args.locations))
    if args.state:
        state = Path(args.state)
    else:
        state = Path(os.environ.get('VIEWER_DATA_ROOT', '/data/czh23/viewer')) / 'astro/state'
    application = Application(catalog, args.web, state, args.registry_seed, args.paired_photometry, args.legacy_web)
    if args.hsc_depth_reference:
        from .hsc_depth import install_reference

        if not application.registry:
            raise ValueError("HSC depth reference requires a result registry")
        report = install_reference(application.registry, Path(args.hsc_depth_reference))
        (state.parent / "hsc_depth_install.json").write_text(json.dumps(report, indent=2))
    if args.locations:
        catalog.roots.update(read_json(args.locations))
    if application.registry:
        from .registry.ingest import start_poller
        from .registry.training_links import start_training_links

        start_poller(application.registry)
        start_training_links(application.registry)
    if (state / "raw-resources.json").is_file():
        catalog.resources.update(read_json(state / "raw-resources.json"))
    server = ThreadingHTTPServer((args.host, args.port), handler(application))
    print(f"Astro Viewer {__version__} ready http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
