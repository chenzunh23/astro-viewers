"""Opus: relocate explicitly approved, quiescent viewer products, retaining old names."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import time

BASE = Path('/home/czh23')
DEST = Path('/data/czh23/viewer')
MOVES = {
    'selected': ('CELLECT/eval/hsctiles/interactive_selected', 'interactive_selected'),
    'sessions': ('CELLECT/eval/hsctiles/interactive_sessions', 'interactive_sessions'),
    'native': ('analysis/native_sam_browser', 'native_sam'),
    'dynamics': ('analysis/2026-11/2026-11-28/prediction_dynamics_viewers', 'history/prediction_dynamics_viewers'),
    'visualizations': ('CELLECT/output/eval_visualizations','history/cellect_eval_visualizations'),
    'eval_visualizations': ('CELLECT/eval/output/eval_visualizations','history/eval_visualizations'),
    'hsc_peak': ('analysis/2026-11/2026-11-29/hsc_heatmap_peak_dynamics/viewer', 'history/hsc_heatmap_peak_dynamics/viewer'),
    'profile': ('analysis/2026-12/2026-12-04/zarr_training_profile', 'temporary/zarr_training_profile'),
}


def users(src):
    hits = []
    for pid in Path('/proc').iterdir():
        if not pid.name.isdecimal():
            continue
        try:
            if pid.stat().st_uid != os.getuid():
                continue
            for fd in [pid/'cwd', *(pid/'fd').iterdir()]:
                try:
                    target = Path(os.readlink(fd))
                    if not target.is_relative_to(src):
                        continue
                    if fd.name != 'cwd' and not target.is_dir():
                        flags = (pid/'fdinfo'/fd.name).read_text().split('flags:')[1].split()[0]
                        if int(flags, 8) & os.O_ACCMODE == os.O_RDONLY:
                            continue
                    hits.append((pid.name, str(target)))
                except (OSError, IndexError):
                    pass
        except OSError:
            pass
    return hits


def exchange(a, b):
    fn = ctypes.CDLL(None, use_errno=True).renameat2
    if fn(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        raise OSError(ctypes.get_errno(), 'atomic directory/link exchange failed')


def move(key):
    sr, dr = MOVES[key]
    src, dst = BASE/sr, DEST/dr
    if src.is_symlink() and src.resolve(strict=True) == dst:
        print('already archived:', src, flush=True)
        return
    if not src.is_dir() or src != src.resolve() or src.stat().st_dev != BASE.stat().st_dev:
        raise ValueError(f'unexpected source: {src}')
    if dst.exists() or dst.is_symlink() or dst != dst.resolve() or DEST.stat().st_dev == src.stat().st_dev:
        raise ValueError(f'unexpected destination: {dst}')
    if active := users(src):
        raise RuntimeError(f'busy source: {active[:4]}')
    origin = src.stat()
    before = shutil.disk_usage(BASE).free
    dst.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=dst.parent, prefix='.'+dst.name+'.copy-'))
    print('copying', src, 'to', stage, flush=True)
    opts = ['rsync', '-aHAXS', '--one-file-system']
    subprocess.run([*opts, str(src)+'/', str(stage)+'/'], check=True)
    delta = subprocess.check_output([*opts, '--dry-run','--checksum','--itemize-changes','--delete',
                                     str(src)+'/', str(stage)+'/'])
    if delta:
        raise RuntimeError(f'copy changed or failed verification: {delta[:400]!r}; retaining original')
    # External relative symlinks must continue to point to their original target.
    for folder, dirs, files in os.walk(stage):
        for name in dirs + files:
            p = Path(folder)/name
            if not p.is_symlink():
                continue
            link = os.readlink(p)
            if not os.path.isabs(link):
                old = src/p.relative_to(stage)
                if not Path(os.path.abspath(old.parent/link)).is_relative_to(src):
                    p.unlink()
                    p.symlink_to(old.parent/link)
    if active := users(src):
        raise RuntimeError(f'source in use; leaving verified copy unswitched: {active[:4]}')
    if not os.path.samestat(src.stat(), origin):
        raise RuntimeError('source root changed')
    stage.rename(dst)
    # No missing-path window: swap the new alias with the source directory.
    with tempfile.TemporaryDirectory(dir=src.parent, prefix='.viewer-switch-') as tmp:
        backup = Path(tmp)/'verified-original'
        backup.symlink_to(dst)
        exchange(src, backup)
        if not (src.is_symlink() and src.resolve(strict=True) == dst and os.path.samestat(backup.stat(), origin)):
            exchange(src, backup)
            raise RuntimeError('alias verification failed; restored original')
        shutil.rmtree(backup)
    summary = dict(source=str(src), destination=str(dst), time=time.time(),
                   free_before=before, free_after=shutil.disk_usage(BASE).free)
    with (DEST/'migration.jsonl').open('a') as out:
        print(json.dumps(summary), file=out)
    print('archived', src, '->', dst, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('keys', nargs='+', choices=MOVES)
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    for key in args.keys:
        move(key)
