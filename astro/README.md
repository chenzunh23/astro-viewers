# Astro Viewer frozen release

Canonical UI and backend, frozen on 2026-12-08 with image inversion. Do not edit a
historical analysis frontend or overwrite its web directory for future releases.
This source snapshot has no FITS, NPZ, catalogs, training state, node_modules or
private API credentials. Existing scientific data are referenced read-only.

## From CELLECT

```bash
# Existing ready status (or a catalog file directly); no inference or image copy.
bash viewer/astro/serve.sh 8778 /path/to/ready_status.json
# Explicit catalog and independent state directory:
bash viewer/astro/serve.sh 8779 '' --catalog /path/to/catalog.json --state /data/czh23/viewer/astro/other-state

# Preview direct multi-checkpoint comparison, using existing catalog data:
CUDA_VISIBLE_DEVICES=1 bash viewer/astro/compare.sh --family sky --epoch 21 \
  --checkpoint 'Compact=/data/czh23/ckpts/space_blue_ordinal_compact1000_sep7_1207/epoch_0021.pt' \
  --checkpoint 'Blue=/data/czh23/ckpts/sam_vit_b_sky_dense_1109/epoch_0021.pt' \
  --tile sam-abell-x+00_y+00-x000_y000 --band F115W --inventory
```

For a mixed-epoch comparison (for example e24/e21/e21), supply every column
with `--checkpoint` and omit `--epoch`. Each column displays the epoch recorded
in its checkpoint. Supplying `--epoch 21` explicitly validates all three against e21.

Remove `--inventory`, add `--status-file /data/czh23/viewer/astro/my_status.json`
to evaluate. No `--tile` / `--band` means all catalogued tiles/bands. Run the
viewer only after the selected status is ready. The served UI is always this
repository's `web`, not an analysis copy. Refresh the browser to load a release.

Image inversion is a display-only checkbox beside Stretch. With linked display,
it changes all main science panels. Candidate stamps retain independent controls.
It reverses science intensity before mask compositing; colored masks, source
markers, invalid-pixel colors and FITS data remain unchanged.

The embedded Astro bridge in `viewer cellect` uses the same canonical backend,
web release and comparison script. Its `--astro-viewer-bundle` is data-only, not
a code checkout. Explicit deployment overrides are `--astro-viewer-source`,
`--astro-viewer-web`, `--astro-viewer-comparison`. New embedded-job logs go to
`$VIEWER_DATA_ROOT/logs/astro_embedded_<job>.log` and server state to
`$VIEWER_DATA_ROOT/astro/embedded-state`; historical catalogs and attachments
continue to be read from the bundle. An inherited `CUDA_VISIBLE_DEVICES` is
retained unless `ASTRO_VIEWER_GPU` explicitly selects a different card.

## Paths, data preservation and rebuilding

- `ASTRO_VIEWER_BUNDLE`: historical data bundle, default
  `/home/czh23/analysis/2026-12/2026-12-05/astro_viewer_sam`. Symlink relocation is
  supported. Only `web/sam-archive`, `web/sam-config`, `web/sam-instances` are used
  as static fallbacks; old index/JS is never loaded from that directory.
- `ASTRO_VIEWER_PRODUCT`: comparison output/cache override; default is
  `$ASTRO_VIEWER_BUNDLE/epoch21_comparison`, preserving old receipts and identity.
  `--base-catalog`, `--product` and all existing comparison flags are retained.
- `VIEWER_DATA_ROOT`: default `/data/czh23/viewer`; new server state defaults to
  `$VIEWER_DATA_ROOT/astro/state`. Existing catalogs retain their registered data
  roots. Use backend `--locations roots.json` for an explicit root relocation.
- `CELLECT_ROOT` and `PYTHON` override the CELLECT code root and Python environment.
  Default Python is `/home/czh23/miniconda3/envs/cellect/bin/python`.
- Frontend uses `frontend/package-lock.json`. From `frontend`, run `npm ci` once,
  then `bash ../build.sh`. `node_modules` is not committed. The prebuilt `web`
  shell is included; rebuilding retains older hashed assets so existing pages
  do not fail during a deployment. Tests: `npm test`; `comparison/test_checkpoint_columns.py`.

## Provenance and dependency boundary

`src/astro_viewer` was copied from product commit
`6c6c22f963cc8470c1d51242205dc366425e5011` (viewer v0.2.0), then patched for
standalone defaults and read-only attachment fallback. The active December UI is
the modified historical `astro_viewer_sam/frontend`, not that product's older UI.
Comparison/materialization code is CELLECT-specific and imports CELLECT model,
Zarr and preprocessing modules. Parent scaling is frozen from CELLECT `2ec3d6b`
inside `comparison/legacy_parent_scaling.py`; no runtime `git show` is needed.

Normal frozen SAM catalogs, overlays, confidence and masks need no product repo.
The optional mock-experiment *registry / SEP remeasurement / HSC-depth* workflows
retain product-specific adapters. They require the upstream product source at
the exact commit above, installed with its optional dependencies. Set
`ASTRO_VIEWER_PRODUCT_SRC=/path/to/pinned/product/src` only for those workflows;
ordinary SAM browsing must not require it. Its local `mock_test_pipeline`
baseline compatibility shim is extended as a namespace when the optional source
is supplied. No whole-product dependency or unpinned auto-download is performed.
