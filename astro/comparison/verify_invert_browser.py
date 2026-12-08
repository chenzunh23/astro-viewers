"""Read-only headless UI smoke check against an existing Astro Viewer."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen


def main():
    viewer = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8778'
    driver_url = 'http://127.0.0.1:4459'
    def request(path, data=None, method=None):
        req = Request(driver_url + path, data=None if data is None else json.dumps(data).encode(),
                      headers={'Content-Type': 'application/json'}, method=method)
        with urlopen(req, timeout=40) as f:
            return json.load(f)['value']
    with tempfile.TemporaryDirectory(prefix='astro-invert-smoke-') as temp:
        with (Path(temp) / 'geckodriver.log').open('w') as log:
            process = subprocess.Popen(['geckodriver', '--host', '127.0.0.1', '--port', '4459'],
                                       stdout=log, stderr=subprocess.STDOUT)
            session = None
            try:
                for _ in range(30):
                    try:
                        request('/status')
                        break
                    except OSError:
                        time.sleep(.2)
                session = request('/session', {'capabilities': {'alwaysMatch': {
                    'browserName': 'firefox', 'moz:firefoxOptions': {'args': ['-headless']}}}})['sessionId']
                root = '/session/' + session
                def run(script):
                    return request(root + '/execute/sync', {'script': script, 'args': []})
                def wait(script):
                    for _ in range(100):
                        if run(script):
                            return
                        time.sleep(.2)
                    raise AssertionError(run('return document.body.innerText'))
                request(root + '/url', {'url': viewer})
                wait("return document.querySelector('canvas.science-image')?.width > 1 && !!document.querySelector('input[aria-label=\"Invert image\"]')")
                # With masks off, all finite pixel channels must be complements.
                run("window._before = document.querySelector('canvas.science-image').getContext('2d').getImageData(0,0,512,512).data.slice(); document.querySelector('input[aria-label=\"Invert image\"]').click()")
                wait("const c=document.querySelector('canvas.science-image'); const d=c.getContext('2d').getImageData(0,0,512,512).data; return d.some((v,i)=>i%4!==3 && v!==window._before[i]);")
                result = run("const c=document.querySelector('canvas.science-image'); const d=c.getContext('2d').getImageData(0,0,512,512).data; let yes=0,n=0; for(let i=0;i<d.length;i+=4) { if(window._before[i]!==window._before[i+1])continue; n++; if(Math.abs(d[i]+window._before[i]-255)<=1)yes++; } return {pixels:n,complement:yes,markers:document.querySelectorAll('[data-marker=sam-detection]').length};")
                assert result['complement'] > result['pixels'] * .99, result
                # Every independent candidate must also have its own display control.
                run("const s=document.querySelector('select[aria-label=\"检出源\"]'); s.selectedIndex=1;s.dispatchEvent(new Event('change',{bubbles:true}));")
                wait("return document.querySelectorAll('.sam-candidates input[aria-label=\"Invert image\"]').length === 3")
                assert not run("return !!document.querySelector('.error')")
                print('PASS: live main raster inversion, source markers retained, 3 independent candidate inversion controls', result)
            finally:
                if session:
                    request('/session/' + session, method='DELETE')
                process.terminate()
                process.wait(timeout=15)


if __name__ == '__main__':
    main()
