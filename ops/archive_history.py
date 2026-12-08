"""Move explicit historical viewer state and closed logs; keep old paths working."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

import archive_cold as cold


MOVES = {
    'astro_injection': ('analysis/2026-12/2026-12-05/astro_viewer_injection', 'history/2026-12-05/astro_viewer_injection'),
    'label': ('analysis/2026-10/2026-10-17/training_zarr_browser', 'state/label'),
    'native_1119': ('analysis/2026-11/2026-11-19/native_sam_browser', 'history/2026-11-19/native_sam_browser'),
    'native_validation': ('analysis/2026-11/2026-11-20/native_sam_browser_validation', 'history/2026-11-20/native_sam_browser_validation'),
    'browser_diagnosis': ('analysis/2026-11/2026-11-01/browser_8813_diagnosis', 'history/2026-11-01/browser_8813_diagnosis'),
    'fits_plan': ('analysis/2026-11/2026-11-04/hsc_browser_fits_plan', 'history/2026-11-04/hsc_browser_fits_plan'),
    'chita_browser': ('analysis/2026-11/2026-11-27/chita_hsc_read_fix/browser', 'history/2026-11-27/chita_hsc_read_fix/browser'),
    'abell_strict': ('analysis/2026-11/2026-11-10/abell_strict_center_evaluation/checkpoints_browser_nms2', 'history/2026-11-10/abell_strict_center_evaluation/checkpoints_browser_nms2'),
    'abell_new_strict': ('analysis/2026-11/2026-11-10/abell_strict_center_evaluation/checkpoints_browser_nms2_new_strict', 'history/2026-11-10/abell_strict_center_evaluation/checkpoints_browser_nms2_new_strict'),
    'export_benchmark': ('analysis/2026-10/2026-10-09/browser_parallel_export', 'history/2026-10-09/browser_parallel_export'),
    'hsc_injection_viewer': ('analysis/2026-12/2026-12-04/hsc_multiband_injection/viewer', 'history/2026-12-04/hsc_multiband_injection/viewer'),
    'large_injection_viewer': ('analysis/2026-12/2026-12-04/large_compact_injection/viewer', 'history/2026-12-04/large_compact_injection/viewer'),
}


def repair_injection_catalogs(apply):
    """Only rebase moved resources, never weaken the catalog root boundary."""
    import sys
    sys.path.insert(0, str(cold.BASE/'CELLECT/viewer/astro/src'))
    from astro_viewer.catalog import Catalog

    for name in ('hsc_multiband_injection', 'large_compact_injection'):
        viewer = cold.DEST / 'history/2026-12-04' / name / 'viewer'
        path = viewer / 'viewer_catalog.json'
        original = path.read_text()
        document = json.loads(original)
        resources = document['resources']
        ids_before = tuple(resources)
        hashes_before = {key: value.get('sha256') for key, value in resources.items()}
        changed = 0
        for resource in resources.values():
            if resource['root'] == 'injection' and resource['relative'].startswith('viewer/'):
                resource['root'] = 'viewer_archive'
                resource['relative'] = resource['relative'][len('viewer/'):]
                changed += 1
        document['roots']['viewer_archive'] = str(viewer)
        assert tuple(resources) == ids_before
        assert hashes_before == {key: value.get('sha256') for key, value in resources.items()}
        catalog = Catalog(document)
        for resource in resources:
            if not catalog.locate(resource).is_file():
                raise FileNotFoundError(catalog.locate(resource))
        print(name, 'rebase', changed, 'verified resources', len(resources), flush=True)
        if apply and changed:
            backup = path.with_name('viewer_catalog.before_viewer_archive.json')
            if backup.exists():
                raise FileExistsError(backup)
            shutil.copy2(path, backup)
            with tempfile.NamedTemporaryFile(dir=viewer, mode='w', encoding='utf-8', delete=False) as out:
                tmp = Path(out.name)
                json.dump(document, out, ensure_ascii=False, indent=2)
                out.write('\n')
            try:
                shutil.copystat(path, tmp)
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)


def digest(path):
    h = sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.digest()


def closed_logs(apply):
    root = cold.BASE / 'CELLECT/output/debug_logs'
    # Today's files can include an interrupted run that will resume; retain them.
    cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    results = []
    for src in sorted(root.iterdir()):
        if src.is_symlink() or not src.is_file():
            continue
        row = {'source': str(src)}
        old = src.stat()
        if old.st_mtime >= cutoff or 'replay' in src.name or old.st_nlink != 1:
            row['status'] = 'retained: today/replay/multiple hardlinks'
        elif active := cold.users(src):
            row['status'] = 'retained: open writer'
            row['writers'] = active
        else:
            dst = cold.DEST / 'history/debug_logs' / src.name
            row.update(destination=str(dst), bytes=old.st_size, status='preview')
            if apply:
                if dst.exists() or dst.is_symlink():
                    raise FileExistsError(dst)
                before = shutil.disk_usage(cold.BASE).free
                dst.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=dst.parent, prefix='.log-copy-') as work:
                    stage = Path(work) / src.name
                    shutil.copy2(src, stage)
                    now = src.stat()
                    unchanged = (now.st_dev, now.st_ino, now.st_size, now.st_mtime_ns) == (old.st_dev, old.st_ino, old.st_size, old.st_mtime_ns)
                    if digest(stage) != digest(src) or not unchanged or cold.users(src):
                        raise RuntimeError(f'log changed during verification: {src}')
                    stage.rename(dst)
                with tempfile.TemporaryDirectory(dir=src.parent, prefix='.log-switch-') as work:
                    backup = Path(work) / src.name
                    backup.symlink_to(dst)
                    cold.exchange(src, backup)
                    if not (src.is_symlink() and src.resolve() == dst and os.path.samestat(backup.stat(), old)):
                        cold.exchange(src, backup)
                        raise RuntimeError(f'log exchange verification failed: {src}')
                    backup.unlink()
                row.update(status='archived', free_before=before, free_after=shutil.disk_usage(cold.BASE).free,
                           time=time.time())
                with (cold.DEST/'history_migration.jsonl').open('a') as out:
                    print(json.dumps(row), file=out)
        results.append(row)
        print(json.dumps(row), flush=True)
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--logs', action='store_true')
    p.add_argument('--repair-injection-catalogs', action='store_true')
    p.add_argument('keys', nargs='*', choices=list(MOVES))
    args = p.parse_args()
    for key in args.keys:
        print(key, MOVES[key], flush=True)
        if args.apply:
            cold.MOVES = MOVES
            cold.move(key)
    if args.logs:
        closed_logs(args.apply)
    if args.repair_injection_catalogs:
        repair_injection_catalogs(args.apply)


if __name__ == '__main__':
    main()
