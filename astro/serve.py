"""Serve the frozen UI/backend against an existing status/catalog, never copy images."""
import argparse
import json
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--status', type=Path, help='Ready evaluation status JSON (or a catalog JSON)')
    source.add_argument('--catalog', type=Path)
    parser.add_argument('--port', type=int, default=8778)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--state', type=Path)
    args, extra = parser.parse_known_args()
    root = Path(__file__).resolve().parent
    bundle = Path(os.environ.get('ASTRO_VIEWER_BUNDLE', '/home/czh23/analysis/2026-12/2026-12-05/astro_viewer_sam'))
    if args.catalog:
        catalog = args.catalog
    else:
        status_path = args.status
        if status_path is None:
            latest = Path('/home/czh23/analysis/2026-12/2026-12-08/astro_viewer_1207')
            status_path = next((p for p in (latest/'all_tiles_all_bands.json', latest/'final_status.json',
                                           latest/'preview_status.json') if p.is_file()), None)
        if status_path is None or not status_path.is_file():
            parser.error(f'No status file: {status_path}. Pass a ready --status or --catalog explicitly.')
        status = json.loads(status_path.read_text())
        if 'experiments' in status and 'resources' in status:
            catalog = status_path
        elif status.get('stage') == 'ready' and status.get('catalog_path'):
            catalog = Path(status['catalog_path'])
        else:
            parser.error(f'{status_path}: status is {status.get("stage")!r}, not ready; do not re-evaluate to fix a wrong status path.')
    if not catalog.is_file():
        parser.error(f'Catalog does not exist: {catalog}')
    data_root = Path(os.environ.get('VIEWER_DATA_ROOT', '/data/czh23/viewer'))
    state = args.state or data_root/'astro/state'
    sys.argv = ['astro_viewer.server', 'serve', '--catalog', str(catalog), '--web', str(root/'web'),
                '--legacy-web', str(bundle/'web'), '--state', str(state), '--host', args.host,
                '--port', str(args.port), *extra]
    from astro_viewer.server import main as serve
    serve()


if __name__ == '__main__':
    main()
