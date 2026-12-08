# Frozen legacy viewers

Three tools share one checked-in implementation here:

| Tool | Canonical code | Historical entry preserved |
| --- | --- | --- |
| 1017 training-label viewer | `label/server.py` + `label/static/` | `~/analysis/2026-10/2026-10-17/training_zarr_browser/server.py` and `start.sh` |
| CELLECT browser | `hsctiles/serve_hsctile_pack_browser.py` | `CELLECT/eval/hsctiles/serve_hsctile_pack_browser.py` |
| Native SAM lab | `hsctiles/serve_native_sam_browser.py` | `CELLECT/eval/hsctiles/serve_native_sam_browser.py` |

The old files are symlinks, not independently editable copies. CELLECT browser,
native SAM lab and label rendering all use the same `hsctiles/browser_core.py`
scaling implementation; SAM mask decoding, confidence, Zarr adapters, source
finding and the loopback portal also remain single shared modules. These
viewers intentionally continue to import CELLECT's dataset/model/geometry code
instead of copying it into the viewer repository. `CELLECT_ROOT` can override
the enclosing checkout path.

## Launch

```bash
cd /home/czh23/CELLECT
PY=/home/czh23/miniconda3/envs/cellect/bin/python
"$PY" -B viewer/legacy/launch.py label -- --root /path/to/zarr --port 8086
"$PY" -B viewer/legacy/launch.py cellect -- --port 8788
"$PY" -B viewer/legacy/launch.py native -- --port 8820 --device cuda:0
"$PY" -B viewer/legacy/launch.py portal -- --port 8800
```

Add `--print-command` before `--` to preview without importing Torch or opening
data. Pass `--help` after `--` for each tool's original option reference. Any
current CELLECT Python environment with the dependencies in `requirements.txt`
can be used. Data-only browsing does not allocate CUDA; enabling model inference
in the CELLECT/native tools still requires a suitable GPU and checkpoints.

## Runtime state is not source code

`VIEWER_DATA_ROOT` defaults to `/data/czh23/viewer`. New CELLECT sessions and
exports are in `interactive_sessions/` and `interactive_selected/`; the native
lab defaults to `native_sam/`. Native `--legacy-output` still allows reading
historical experiments. Existing sessions are not renamed or restarted by this
source relocation.

The label viewer keeps its SQLite indices, lock/PID/instance files and managed
background logs in `$VIEWER_DATA_ROOT/state/label` (override with
`LABEL_VIEWER_STATE_DIR`). Its static source remains next to `server.py`.
Historical indices may be reused by pointing `LABEL_VIEWER_STATE_DIR` at the
archived 1017 viewer directory. The shared loopback portal deliberately keeps
its compatibility registry at `~/.cache/cellect/browser_portal`; a storage
migration must preserve a symlink there while active servers are registered.

Run lightweight packaging checks with:

```bash
"$PY" -B viewer/legacy/test_packaging.py
```
