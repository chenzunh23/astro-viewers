"""Index completed real-sky visual panels independently from mock evaluations."""

from pathlib import Path

from astro_viewer.catalog import contained, digest, file_hash, read_json
from .ingest import resolve_run


def refresh_visuals(registry, spec):
    changes, errors = [], []
    for run in spec["run_ids"]:
        artifacts = resolve_run(registry.catalog, run) / "artifacts"
        for step in sorted((artifacts / "validation_visual").glob("step_*")):
            try:
                status_path, manifest_path = step / "status.json", step / "manifest.json"
                if not status_path.is_file() or not manifest_path.is_file():
                    continue
                status = read_json(status_path)
                if status.get("status") != "succeeded":
                    continue
                provenance = read_json(artifacts / "provenance.json")
                if provenance.get("preflight") and not spec.get("allow_preflight"):
                    continue
                manifest = read_json(manifest_path)
                if manifest["schema"] != "hsc.grouped_visual.v1":
                    raise ValueError("Unsupported HSC visual schema")
                checkpoint = contained(
                    artifacts, Path(manifest["checkpoint"]).relative_to(artifacts)
                )
                if not checkpoint.is_file():
                    continue
                microstep = manifest["microstep"]
                if (
                    step.name != f"step_{microstep:09d}"
                    or checkpoint.stem != step.name
                    or status["microstep"] != microstep
                    or status["model_sha256"] != manifest["model_sha256"]
                ):
                    raise ValueError("Visual model/checkpoint/step mismatch")
                manifest_hash = file_hash(manifest_path)
                if status["manifest_sha256"] != manifest_hash:
                    raise ValueError("Incomplete or modified visual manifest")
                paths = [contained(step, relative) for relative in manifest["files"]]
                stamp = digest(
                    [
                        (str(p), p.stat().st_size, p.stat().st_mtime_ns)
                        for p in [status_path, manifest_path, checkpoint, *paths]
                    ]
                )
                key = digest([spec["id"], run, microstep])
                with registry.lock:
                    saved = registry.store.meta("hsc_visuals", {})
                    if saved.get(key, {}).get("fingerprint") == stamp:
                        continue
                for relative, expected in manifest["files"].items():
                    if file_hash(contained(step, relative)) != expected:
                        raise ValueError("Visual FITS hash mismatch: " + relative)
                groups = []
                with registry.lock, registry.store.db:
                    alias = "hsc-visual-" + key[:20]
                    registry.catalog.roots[alias] = str(step)
                    for group in manifest["groups"]:
                        if set(group["panels"]) != {"coadd", "prediction", "difference"}:
                            raise ValueError("Incomplete visual group")
                        panels = {}
                        for name, relative in group["panels"].items():
                            if relative not in manifest["files"]:
                                raise ValueError("Unverified visual FITS")
                            panels[name] = registry.catalog.add(alias, relative, format="fits")
                        groups.append({**group, "panels": panels})
                    entry = dict(
                        id=key,
                        model_id=spec["model_id"],
                        label=registry.store.get("models", spec["model_id"])["label"],
                        step=microstep,
                        run_id=run,
                        checkpoint=str(checkpoint),
                        model_sha256=manifest["model_sha256"],
                        recipe=manifest["recipe"],
                        groups=groups,
                        population=manifest["population"],
                        preprocessor=manifest["preprocessor"],
                        fingerprint=stamp,
                        scope="preflight" if provenance.get("preflight") else "formal",
                    )
                    saved = registry.store.meta("hsc_visuals", {})
                    saved[key] = entry
                    registry.store.set_meta("hsc_visuals", saved)
                    registry.persist()
                    registry.store.bump()
                changes.append(dict(source=str(step), visual=key))
            except (ValueError, KeyError, OSError, TypeError) as error:
                errors.append(dict(source=str(step), error=str(error)))
    return changes, errors
