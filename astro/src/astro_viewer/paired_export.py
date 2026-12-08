"""Aggregate audited paired tables; retain exact populations and checkpoint identities."""

import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

import numpy as np
import pandas as pd

from .catalog import contained, file_hash

IDENTITY = ["requested_mag", "image_id", "src_id", "template", "x", "y", "truth_flux"]
QUANTILES = ["p05", "q25", "median", "q75", "p95"]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")))


def boxes(values):
    values = np.asarray(values, dtype=np.float64)
    if len(values) < 2 or not np.isfinite(values).all():
        raise ValueError("Paired photometry requires finite, complete samples")
    q = np.quantile(values, [0.05, 0.25, 0.5, 0.75, 0.95])
    return dict(
        zip(QUANTILES, map(float, q), strict=True),
        n=len(values),
        mean=float(values.mean()),
        std=float(values.std(ddof=1)),
        min=float(values.min()),
        max=float(values.max()),
        outliers=values[(values < q[0]) | (values > q[4])].tolist(),
    )


def validate_pair(frame, reference, groups, sources, magnitudes):
    frame = frame.sort_values(["requested_mag", "image_id", "src_id"]).reset_index(drop=True)
    if len(frame) != groups * sources * len(magnitudes):
        raise ValueError("Incomplete paired simulation population")
    if frame.duplicated(["requested_mag", "image_id", "src_id"]).any():
        raise ValueError("Duplicate paired source identity")
    if not np.isfinite(frame[IDENTITY + ["noise_flux", "measured_flux"]]).all().all():
        raise ValueError("Nonfinite paired simulation values")
    if not (frame.truth_flux > 0).all():
        raise ValueError("GT must be measured positive clean aperture flux")
    np.testing.assert_array_equal(frame.requested_mag.unique(), magnitudes)
    if reference is not None:
        pd.testing.assert_frame_equal(frame[IDENTITY], reference[IDENTITY], check_exact=True)
    first = frame[frame.requested_mag.eq(magnitudes[0])]
    expected = pd.MultiIndex.from_product([range(groups), range(sources)])
    if not expected.equals(pd.MultiIndex.from_frame(first[["image_id", "src_id"]])):
        raise ValueError("Missing fixed-position simulation samples")
    for mag in magnitudes:
        part = frame[frame.requested_mag.eq(mag)]
        pd.testing.assert_frame_equal(
            first[["image_id", "src_id", "template", "x", "y", "noise_flux"]].reset_index(
                drop=True
            ),
            part[["image_id", "src_id", "template", "x", "y", "noise_flux"]].reset_index(drop=True),
            check_exact=True,
        )
    return frame


class Exporter:
    def __init__(self, output, state):
        self.output = output
        with sqlite3.connect(f"file:{state / 'registry.sqlite'}?mode=ro", uri=True) as db:
            self.checkpoints = [
                json.loads(r[0]) for r in db.execute("SELECT document FROM checkpoints")
            ]
            self.numbers = dict(db.execute("SELECT model_id,model_no FROM model_records"))
        self.cohorts = {}
        self.inputs = []
        self.skipped = []
        self.file_checks = {}

    def seed(self, manifest):
        """Keep published cohorts/assets intact and route HSC companion operators."""
        document = json.loads(manifest.read_text())
        if document.get("schema") != "astro-viewer.paired-photometry.v1":
            raise ValueError("Expected paired-photometry.v1")
        roots = set()
        for cohort in document["cohorts"]:
            self.cohorts[cohort["id"]] = cohort
            for spec in cohort["series"]:
                source = contained(manifest.parent, spec["file"])
                if file_hash(source) != spec["sha256"]:
                    raise ValueError("Frozen paired series SHA256 mismatch")
                payload = json.loads(source.read_text())
                if payload["id"] != spec["id"]:
                    raise ValueError("Frozen paired series identity mismatch")
                target = contained(self.output, spec["file"])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if cohort["band"] == "HSC-I":
                    roots.add(Path(payload["provenance"]["contract"]).parent)
        return sorted(roots)

    def targets(self, info, *, tensor_identity=False):
        sha = info.get("sha256", info.get("checkpoint_sha256"))
        matches = [
            c
            for c in self.checkpoints
            if c.get("verified")
            and c.get("weights") == sha
            and c.get("step") == info.get("weight_step", info["step"])
        ]
        if not matches and tensor_identity:
            # JWST registries use tensor identities, while simulations attest the file hash.
            path = Path(info["checkpoint"])
            if str(path) not in self.file_checks:
                self.file_checks[str(path)] = file_hash(path) if path.is_file() else None
            if self.file_checks[str(path)] == sha:
                matches = [
                    c
                    for c in self.checkpoints
                    if c.get("verified")
                    and c.get("path") == str(path)
                    and c.get("step") == info["step"]
                ]
        if not matches:
            self.skipped.append(
                {"checkpoint": info, "reason": "No exact verified registry checkpoint"}
            )
            return None
        model_ids = {c["model_id"] for c in matches}
        if len(model_ids) != 1:
            raise ValueError("Ambiguous model identity for paired checkpoint")
        mid = matches[0]["model_id"]
        return dict(
            model_id=mid,
            checkpoint_ids=[c["id"] for c in matches],
            registry_weights={c["id"]: c["weights"] for c in matches},
            checkpoint_file_sha256=sha,
            step=info.get("weight_step", info["step"]),
            label=f"#{self.numbers[mid]} / {info.get('weight_step', info['step']):,} step",
        )

    def read(self, path):
        receipt = json.loads((path.parent / "complete.json").read_text())
        if receipt.get("status") != "succeeded" or receipt.get("forced_sha256") != file_hash(path):
            raise ValueError(f"Unverified paired table: {path}")
        self.inputs.append(dict(path=str(path), sha256=receipt["forced_sha256"]))
        return pd.read_parquet(path)

    def cohort(self, reference, spec, band, radius, operator, zp, gt_definition):
        groups, sources = spec["groups"], spec["sources_per_group"]
        mags = spec["magnitudes"]
        reference = validate_pair(reference, None, groups, sources, mags)
        if spec.get("bundle_sha256"):
            simulation = {"bundle_sha256": spec["bundle_sha256"]}
        elif all(key in spec for key in ("seed", "power_sha256", "psf_sha256", "templates")):
            simulation = {
                key: spec[key] for key in ("seed", "power_sha256", "psf_sha256", "templates")
            }
        else:
            raise ValueError("Missing fixed background/PSF input identity")
        # Entire coadd pair + truth/coordinates guard both pairing and compatible controls.
        content = (
            reference[IDENTITY + ["noise_flux", "measured_flux"]].to_numpy(dtype="<f8").tobytes()
        )
        cid = hashlib.sha256(
            content
            + f"{band}:{radius}:{operator}:{zp}".encode()
            + json.dumps(simulation, sort_keys=True).encode()
        ).hexdigest()
        if cid in self.cohorts:
            return self.cohorts[cid], reference
        first = reference[reference.requested_mag.eq(mags[0])]
        sigma = float(first.noise_flux.std(ddof=1))
        if not sigma > 0:
            raise ValueError("Invalid coadd blank aperture sigma")
        bins = []
        for mag in mags:
            gt = reference[reference.requested_mag.eq(mag)].truth_flux.to_numpy()
            measured = zp - 2.5 * np.log10(gt)
            if operator != "linear_r5" and np.ptp(measured) > 2e-6:
                raise ValueError("A magnitude bin is not equal aperture GT flux")
            bins.append(
                dict(
                    mag=float(np.median(measured)),
                    requested_mag=mag,
                    gt_flux=float(np.median(gt)),
                    snr=float(np.median(gt) / sigma),
                    **(
                        {"gt_magnitude_range": [float(measured.min()), float(measured.max())]}
                        if operator == "linear_r5"
                        else {}
                    ),
                )
            )
        cohort = dict(
            id=cid,
            band=band,
            k=8,
            radius=radius,
            operator=operator,
            zeropoint=zp,
            groups=groups,
            positions=groups * sources,
            bins=bins,
            sigma_aperture=sigma,
            sigma_estimator="Unclipped sample std (ddof=1) of paired Coadd blank aperture flux",
            magnitude3sigma=float(zp - 2.5 * np.log10(3 * sigma)),
            gt_definition=gt_definition,
            simulation_identity=simulation,
            series=[],
        )
        self.cohorts[cid] = cohort
        return cohort, reference

    def add(self, cohort, frame, reference, spec, target, role, variant, provenance):
        frame = validate_pair(
            frame, reference, spec["groups"], spec["sources_per_group"], spec["magnitudes"]
        )
        identity = json.dumps(
            [cohort["id"], target.get("model_id"), target.get("checkpoint_ids"), variant],
            sort_keys=True,
        )
        sid = hashlib.sha256(identity.encode()).hexdigest()
        rows = []
        for index, mag in enumerate(spec["magnitudes"]):
            part = frame[frame.requested_mag.eq(mag)]
            error = part.measured_flux.to_numpy() - part.truth_flux.to_numpy()
            rows.append(
                dict(
                    slot=index, raw=boxes(error), relative=boxes(error / part.truth_flux.to_numpy())
                )
            )
        blank = boxes(frame[frame.requested_mag.eq(spec["magnitudes"][0])].noise_flux)
        value = dict(
            id=sid,
            **target,
            role=role,
            variant=variant,
            rows=rows,
            blank=blank,
            provenance=provenance,
        )
        previous = next((s for s in cohort["series"] if s["id"] == sid), None)
        if previous:
            old = json.loads((self.output / previous["file"]).read_text())
            if old["rows"] != rows or old["blank"] != blank:
                raise ValueError("Same checkpoint/cohort/variant produced different measurements")
            return
        file = f"paired-series/{sid}.json"
        write(self.output / file, value)
        cohort["series"].append(
            dict(
                **{k: v for k, v in value.items() if k not in ("rows", "blank", "provenance")},
                file=file,
                sha256=file_hash(self.output / file),
            )
        )

    def hsc(self, root):
        spec = json.loads((root / "contract.json").read_text())
        review = json.loads((root / "review.json").read_text())
        if review.get("status") != "passed":
            raise ValueError(f"Missing passed HSC review: {root}")
        if review.get("contract_sha256") and review["contract_sha256"] != file_hash(
            root / "contract.json"
        ):
            raise ValueError("HSC review contract SHA256 mismatch")

        combined = root / "forced.parquet"
        if combined.is_file():
            tables = {combined: self.read(combined)}
            control = tables[combined][tables[combined].arm.eq("coadd")]
            infos = {
                arm: {**info, "checkpoint": info["original_checkpoint"]}
                for arm, info in spec["models"].items()
            }
            files = [(combined, arm) for arm in spec["arms"]]
        else:
            paths = list(root.glob("worker*/*/forced.parquet"))
            coadd = next((p for p in paths if p.parent.name == "coadd"), None)
            if coadd is None:
                raise ValueError(f"Missing paired coadd control: {root}")
            tables = {p: self.read(p) for p in paths}
            control = tables[coadd]
            infos = {c["arm"]: c for c in spec["manifest"]["checkpoints"]}
            files = [(p, p.parent.name) for p in paths]

        definitions = {
            "pipeline_r5": "r=5 px clean-injection photometry; Background2D(32,3), "
            "center aperture, clipped median annulus 10–15 px",
            "linear_r5": "Fixed r=5 px pixel-center aperture sum on both output and "
            "clean injected source image; no background subtraction or annulus",
        }
        for operator, definition in definitions.items():
            reference = control[control.operator.eq(operator)]
            # A legacy table may have only one measured operator. Do not substitute
            # its fluxes for an absent branch or recompute measurements in the Viewer.
            if reference.empty:
                continue
            cohort, ref = self.cohort(reference, spec, "HSC-I", 5, operator, 27, definition)
            for path, arm in files:
                data = tables[path]
                data = data[data.operator.eq(operator)]
                if arm == "coadd":
                    target = dict(
                        model_id="coadd",
                        checkpoint_ids=[],
                        registry_weights={},
                        label="Coadd",
                        step=None,
                    )
                    frame, role, variant = ref, "coadd", "HSC weighted coadd"
                else:
                    receipt = json.loads((path.parent / "complete.json").read_text())
                    info = (
                        receipt.get("checkpoint")
                        or infos.get(arm)
                        or (
                            spec.get("manifest", {}).get("baseline")
                            if arm
                            == spec.get("manifest", {}).get("baseline", {}).get("arm", "base48000")
                            else None
                        )
                    )
                    if not info:
                        raise ValueError(f"Missing checkpoint provenance: {path}")
                    target = self.targets(info)
                    if target is None:
                        continue
                    frame = data[data.arm.eq(arm)] if path == combined else data
                    role = (
                        "baseline"
                        if arm
                        == spec.get("manifest", {}).get("baseline", {}).get("arm", "base48000")
                        else "model"
                    )
                    variant = (
                        "Frozen legacy HSC paired inference"
                        if path == combined
                        else "Native HSC preprocessing"
                        + (" · restore clip" if info.get("restore_clip") else " · unclamped output")
                    )
                self.add(
                    cohort,
                    frame,
                    ref,
                    spec,
                    target,
                    role,
                    variant,
                    dict(
                        table=str(path),
                        table_sha256=file_hash(path),
                        contract=str(root / "contract.json"),
                        contract_sha256=file_hash(root / "contract.json"),
                        review_sha256=file_hash(root / "review.json"),
                    ),
                )

    def jwst(self, root):
        spec = json.loads((root / "contract.json").read_text())
        receipt = json.loads((root / "complete.json").read_text())
        if receipt.get("audit", {}).get("status") != "passed":
            raise ValueError("JWST table has no passed numerical audit")
        data = self.read(root / "forced.parquet")
        data = data[data.operator.eq("native")]
        cohort, ref = self.cohort(
            data[data.arm.eq("coadd")],
            spec,
            spec["band"],
            spec["radius"],
            "native",
            27.461825709242483,
            "Clean injected source image, linear native aperture sum; "
            "output photometry subtracts Gaussian global background, no annulus",
        )
        targets = [
            dict(
                arm="coadd",
                model_id="coadd",
                checkpoint_ids=[],
                registry_weights={},
                label="Coadd · long-demo",
                step=None,
                role="coadd",
            )
        ]
        for info in spec["models"]:
            target = self.targets(info, tensor_identity=True)
            if target:
                targets.append(
                    dict(
                        **target,
                        arm=info["arm"],
                        role="baseline" if info["arm"] == "parent" else "model",
                    )
                )
        for item in targets:
            arm, role = item.pop("arm"), item.pop("role")
            variant = (
                "Long-demo coadd"
                if arm == "coadd"
                else "Paired simulation · upper-only native injection preprocessing"
            )
            self.add(
                cohort,
                data[data.arm.eq(arm)],
                ref,
                spec,
                item,
                role,
                variant,
                dict(
                    table=str(root / "forced.parquet"),
                    table_sha256=receipt["forced_sha256"],
                    contract=str(root / "contract.json"),
                    contract_sha256=file_hash(root / "contract.json"),
                ),
            )
