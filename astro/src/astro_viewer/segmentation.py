"""Reconstruct preview SEP labels using the frozen HSC detection contract."""

from dataclasses import asdict
import copy
import importlib.metadata
import threading

import numpy as np
from astropy.io import fits

from .catalog import digest, file_hash, read_json
from .registry.identity import metadata


def hsc_recipe(source):
    cfg = metadata(source).get("summary", {}).get("configuration", {})
    if cfg.get("suite") != "hsc_h2_sep" or cfg.get("version") != 2:
        return None
    # Only this version defines conv filtering and global SEP RMS. Other suites
    # need their own recorded detector, rather than guessed defaults.
    from mock_test_pipeline.sep_backend import SepDetectionConfig

    config = SepDetectionConfig(
        threshold=cfg["threshold"],
        minarea=cfg["minarea"],
        filter_type="conv",
        background_rms_mode="global",
        background_mesh_size=cfg["detection_background"]["box"],
        background_filter_size=cfg["detection_background"]["filter"],
        deblend_nthresh=cfg["deblend_nthresh"],
        deblend_cont=cfg["deblend_cont"],
    )
    return dict(config=asdict(config), kernel=cfg["kernel"])


class PreviewSegmentation:
    def __init__(self, registry):
        self.registry = registry
        self.lock = threading.Lock()

    def decorate(self, entry):
        """Also annotate previously imported cards, without changing saved metadata."""
        entry = copy.deepcopy(entry)
        with self.registry.lock:
            available = {
                p["panel"]["image"]
                for row in self.registry.store.all("results")
                if row.get("verified") and hsc_recipe(row["source"])
                for p in row["preview"].values()
            }
        for group in entry.get("groups_data", {}).values():
            for panel in group.get("panels", {}).values():
                panel["segmentation_available"] = panel.get("image") in available
        return entry

    def get(self, resource):
        r = self.registry
        with r.lock:
            matches = [
                row
                for row in r.store.all("results")
                if row.get("verified")
                and any(p["panel"].get("image") == resource for p in row["preview"].values())
            ]
            recipes = [hsc_recipe(row["source"]) for row in matches]
            recipes = [recipe for recipe in recipes if recipe]
            if not recipes:
                raise ValueError("This preview has no recorded segmentation recipe")
            if len({digest(recipe) for recipe in recipes}) != 1:
                raise ValueError("Ambiguous segmentation detection configuration")
            recipe = recipes[0]
            image = r.catalog.locate(resource)
            recorded = r.catalog.resources[resource]["sha256"]
        with self.lock:
            if file_hash(image) != recorded:
                raise ValueError("Preview image SHA256 mismatch")
            from mock_test_pipeline import sep_backend

            identity = dict(
                schema="hsc-preview-segmentation.v1",
                image_sha256=recorded,
                recipe=recipe,
                detector_sha256=file_hash(sep_backend.__file__),
                sep_version=importlib.metadata.version("sep"),
            )
            key = digest(identity)
            relative = f"segmentation/{key}.fits"
            path = r.state / "generated" / relative
            receipt = path.with_suffix(".json")
            if not path.is_file() or not receipt.is_file():
                detection = sep_backend.detect_sep(
                    fits.getdata(image),
                    np.asarray(recipe["kernel"], dtype=np.float32),
                    sep_backend.SepDetectionConfig(**recipe["config"]),
                )
                path.parent.mkdir(parents=True, exist_ok=True)
                fits.PrimaryHDU(detection.segmentation.astype(np.int32)).writeto(
                    path, overwrite=True
                )
                import json

                receipt.write_text(
                    json.dumps(
                        dict(
                            **identity, sha256=file_hash(path), detections=len(detection.detections)
                        )
                    )
                )
            saved = read_json(receipt)
            if saved["sha256"] != file_hash(path):
                raise ValueError("Cached segmentation SHA256 mismatch")
            with r.lock:
                sid = r.catalog.add(r.alias, relative, format="fits", kind="segmentation")
                r.persist()
                r.store.db.commit()
            return dict(resource=sid, detections=saved["detections"], provenance=identity)
