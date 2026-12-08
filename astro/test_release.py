"""Smoke test the standalone backend and read-only legacy attachments; no inference."""
import json
from pathlib import Path
import sys
import tempfile
import warnings
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from astro_viewer.catalog import Catalog
from astro_viewer.server import Application, handler


def main():
    source = Path(sys.argv[1])
    value = json.loads(source.read_text())
    catalog_path = Path(value['catalog_path']) if 'catalog_path' in value else source
    catalog = Catalog(json.loads(catalog_path.read_text()))
    warnings.filterwarnings('ignore', category=Warning, module='astropy.wcs.wcs')
    legacy_web = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(
        '/home/czh23/analysis/2026-12/2026-12-05/astro_viewer_sam/web')
    with tempfile.TemporaryDirectory(prefix='astro-release-test-') as temp:
        app = Application(catalog, ROOT/'web', temp, legacy_web=legacy_web)
        RequestHandler = handler(app)
        RequestHandler.log_message = lambda self, *args: None
        server = ThreadingHTTPServer(('127.0.0.1', 0), RequestHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def fetch(route, **query):
            with urlopen(f'http://127.0.0.1:{server.server_port}{route}?{urlencode(query)}', timeout=15) as response:
                return response.read()
        def read(route, **query):
            return json.loads(fetch(route, **query))
        try:
            assert b'assets/index-' in fetch('/')
            assert b'zscaleLimits' in fetch('/shared/science.js')
            assert 'ground' in json.loads(fetch('/sam-config/experiments.json'))
            experiments = read('/api/catalog')['experiments']
            entry = read('/api/experiment', id=experiments[0]['id'])
            count = 0
            for band in entry['groups_data'].values():
                for panel in band['panels'].values():
                    if not panel.get('image'):
                        continue
                    assert read('/api/image-info', id=panel['image'])['hdus']
                    if panel.get('metadata'):
                        meta = read('/api/json', id=panel['metadata'])
                        assert 'catalogs' in meta
                        if meta.get('mask_layer_resource'):
                            assert 'instances' in read('/api/json', id=meta['mask_layer_resource'])
                    count += 1
            assert count
            print(f'PASS: standalone backend/UI, historical configuration and {count} original image/mask panels')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == '__main__':
    main()
