#!/usr/bin/env python3
"""Read-only, paginated FITS/Zarr training-data browser."""
import os
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[k]='1'
import argparse
import json
import logging
import mimetypes
import fcntl
import hashlib
import http.client
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs,quote
HERE=Path(__file__).resolve().parent
CELLECT_ROOT=Path(os.environ.get('CELLECT_ROOT',str(HERE.parents[2]))).expanduser().resolve()
sys.path.insert(0,str(CELLECT_ROOT))
STATE=Path(os.environ.get('LABEL_VIEWER_STATE_DIR',str(Path(os.environ.get('VIEWER_DATA_ROOT','/data/czh23/viewer'))/'state/label'))).expanduser()
DEFAULT_ROOT=Path('/data/czh23/analysis/2026-10/2026-10-23/training_zarr_cosmos2_gaia24/zarr')

def option(argv,name,default=None):
    value=default
    for i,item in enumerate(argv):
        if item==name and i+1<len(argv):value=argv[i+1]
        elif item.startswith(name+'='):value=item.split('=',1)[1]
    return value

def running_instances():
    """Read actual process arguments; PID files alone cannot establish identity."""
    found=[]
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        try:
            if proc.stat().st_uid!=os.getuid():continue
            argv=[s.decode() for s in (proc/'cmdline').read_bytes().split(b'\0') if s]
            if not argv or 'python' not in Path(argv[0]).name:continue
            if any(s in argv for s in ('--background','--stop','--list','--index-only')):continue
            cwd=proc/'cwd'
            if not any(s.endswith('server.py') and (Path(s) if Path(s).is_absolute() else cwd/s).resolve()==Path(__file__).resolve() for s in argv):continue
            root=Path(option(argv,'--root',str(DEFAULT_ROOT))).expanduser().resolve()
            port=int(option(argv,'--port',8086));pid=int(proc.name)
            try:log=str((proc/'fd/1').resolve())
            except OSError:log=str(STATE/f'server_{port}.log')
            found.append(dict(pid=pid,port=port,root=str(root),host=option(argv,'--host','127.0.0.1'),log=log,
                              pid_file=option(argv,'--pid-file',str(STATE/f'server_{port}.pid'))))
        except (OSError,ValueError,UnicodeError):continue
    return sorted(found,key=lambda row:row['port'])

def request_json(host,port,path,timeout=1):
    if host in ('0.0.0.0','::'):host='127.0.0.1'
    conn=http.client.HTTPConnection(host,port,timeout=timeout)
    try:
        conn.request('GET',path);response=conn.getresponse()
        if response.status!=200:raise RuntimeError(f'HTTP {response.status}')
        return json.loads(response.read())
    finally:conn.close()

def publish_instance(row,portal_port=8800,name=None):
    STATE.mkdir(parents=True,exist_ok=True)
    Path(STATE/f'server_{row["port"]}.pid').write_text(str(row['pid'])+'\n')
    path=STATE/f'server_{row["port"]}.json';tmp=path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n');tmp.replace(path)
    if not portal_port or portal_port==row['port']:return False
    try:
        sys.path.insert(0,str(CELLECT_ROOT))
        from eval.hsctiles.browser_portal import register_backend,ensure_portal
        root=Path(row['root']);label=name or f'Training Zarr · {root.parent.name if root.name=="zarr" else root.name}'
        register_backend(row['port'],label,pid=row['pid'],root=str(root))
        ensure_portal(portal_port)
        return True
    except Exception as exc:
        print(f'Portal unavailable: {exc}; direct browser remains available',file=sys.stderr,flush=True)
        return False

def cleanup_instance(row):
    for path in [STATE/f'server_{row["port"]}.pid',Path(row['pid_file']),STATE/'server.pid']:
        try:
            if int(path.read_text().strip())==row['pid']:path.unlink()
        except (OSError,ValueError):pass
    path=STATE/f'server_{row["port"]}.json'
    try:
        if json.loads(path.read_text()).get('pid')==row['pid']:path.unlink()
    except (OSError,ValueError):pass
    sys.path.insert(0,str(CELLECT_ROOT))
    from eval.hsctiles.browser_portal import DEFAULT_REGISTRY,unregister_backend
    try:
        item=json.loads((DEFAULT_REGISTRY/f'{row["port"]}.json').read_text())
        if item.get('pid')==row['pid']:unregister_backend(row['port'],item['token'])
    except (OSError,ValueError,KeyError):pass

def wait_instance(row,timeout):
    deadline=time.monotonic()+timeout;last='no HTTP response'
    while time.monotonic()<deadline:
        if not any(p['pid']==row['pid'] for p in running_instances()):
            raise RuntimeError(f'Browser PID {row["pid"]} exited; inspect {row["log"]}')
        try:
            state=request_json(row['host'],row['port'],'/api/status')
            print(f'HTTP ready: port={row["port"]}; index_ready={state.get("ready")}; root={row["root"]}',flush=True)
            return
        except Exception as exc:last=str(exc)
        time.sleep(.2)
    raise RuntimeError(f'HTTP not ready after {timeout}s: {last}; inspect {row["log"]}')

def manage_instance(a):
    with (HERE/'.instances.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        instances=running_instances()
        if a.list:
            print(json.dumps(instances,ensure_ascii=False,indent=2));return
        if a.stop:
            matches=[r for r in instances if (r['root']==str(Path(a.root).expanduser().resolve()) if a.root else r['port']==(a.port or 8086))]
            if a.root and a.port is not None:matches=[r for r in matches if r['port']==a.port]
            if not matches:print('No matching training Zarr browser');return
            for row in matches:
                os.kill(row['pid'],signal.SIGTERM)
                deadline=time.monotonic()+10
                while any(r['pid']==row['pid'] for r in running_instances()) and time.monotonic()<deadline:time.sleep(.1)
                if any(r['pid']==row['pid'] for r in running_instances()):raise RuntimeError(f'PID {row["pid"]} is still stopping; try again later')
                cleanup_instance(row);print(f'Stopped PID {row["pid"]}, port {row["port"]}, root={row["root"]}')
            return
        root=Path(a.root or DEFAULT_ROOT).expanduser().resolve()
        if not root.is_dir():raise ValueError(f'Zarr root is not a directory: {root}')
        same=next((r for r in instances if r['root']==str(root)),None)
        if same:
            print(f'Already running for this Zarr: PID {same["pid"]}, port {same["port"]}; reusing it',flush=True)
            wait_instance(same,a.start_timeout);portal_ready=publish_instance(same,a.portal_port,a.name)
            print(f'Unified entry: http://127.0.0.1:{a.portal_port}/browser/{same["port"]}/' if portal_ready else f'Direct port: {same["port"]}')
            return
        ports=[a.port] if a.port is not None else range(8086,8186)
        chosen=None
        for port in ports:
            if port==a.portal_port:continue
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
                try:probe.bind((a.host,port));chosen=port;break
                except OSError:continue
        if chosen is None:raise RuntimeError(f'Port {a.port or "8086..8185"} is unavailable; choose another PORT (existing browsers were not changed)')
        STATE.mkdir(parents=True,exist_ok=True)
        pid_file=Path(a.pid_file or STATE/f'server_{chosen}.pid').resolve();log=STATE/f'server_{chosen}.log'
        cmd=[sys.executable,'-u',str(Path(__file__).resolve()),'--root',str(root),'--host',a.host,'--port',str(chosen),
             '--workers',str(a.workers),'--cache-mb',str(a.cache_mb),'--pid-file',str(pid_file),'--portal-port',str(a.portal_port)]
        if a.reindex:cmd.append('--reindex')
        if a.name:cmd+=['--name',a.name]
        with log.open('ab') as output:
            process=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
        row=dict(pid=process.pid,port=chosen,root=str(root),host=a.host,log=str(log),pid_file=str(pid_file))
        print(f'Starting PID {process.pid}; log {log}',flush=True)
        wait_instance(row,a.start_timeout)
        portal_ready=publish_instance(row,a.portal_port,a.name)
        print(f'Unified entry: http://127.0.0.1:{a.portal_port}/browser/{chosen}/' if portal_ready else f'Direct port: {chosen}')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):logging.getLogger('http').info(fmt,*args)
    def send(self,body,ctype='application/json; charset=utf-8',status=200,filename=None):
        if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        if isinstance(body,str):body=body.encode()
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)))
        if filename:self.send_header('Content-Disposition',"inline; filename*=UTF-8''"+quote(filename,safe=''))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        from data import export_filename
        p=urlparse(self.path);q={k:v[-1] for k,v in parse_qs(p.query,keep_blank_values=True).items()}
        index=self.server.index;render=self.server.renderer
        try:
            if p.path in ('/','/app.js','/style.css','/tilemap.js'):
                name={'/':'index.html','/app.js':'app.js','/style.css':'style.css','/tilemap.js':'tilemap.js'}[p.path]
                path=HERE/'static'/name;self.send(path.read_bytes(),mimetypes.guess_type(name)[0]+'; charset=utf-8');return
            if p.path=='/api/options':
                self.server.gaia.ensure();result=index.options();result['gaia_status']=self.server.gaia.status;self.send(result);return
            if p.path=='/api/gaia/status':self.server.gaia.ensure();self.send(self.server.gaia.status);return
            if p.path=='/api/status':self.send(index.status);return
            if p.path=='/api/colorbar':
                from rendering import png,colormaps,np
                self.send(png(colormaps.get_cmap(q.get('cmap','magma'))(np.tile(np.linspace(0,1,256),(14,1)))[...,:3]),'image/png');return
            if not index.status['ready']:self.send({'error':'索引建立中','status':index.status},status=503);return
            if q.get('gaia')=='1':
                self.server.gaia.ensure()
                if not self.server.gaia.status['ready']:
                    self.send({'error':'Gaia 索引建立中','status':self.server.gaia.status},status=503);return
            if p.path=='/api/page':self.send(index.page(q))
            elif p.path=='/api/tilemap':self.send(self.server.tilemap.build(q))
            elif p.path=='/api/locate':self.send(self.server.tilemap.locate(q['tile'],q.get('size',4),gaia=q.get('gaia')=='1'))
            elif p.path=='/api/meta':self.send(render.metadata(q['token'],q.get('ignore')=='1',zarr_only=q.get('gaia')=='1'))
            elif p.path=='/api/pixel':self.send(render.pixel(q['token'],float(q['x']),float(q['y'])))
            elif p.path=='/api/image':
                f=index.frame(q['token']);name=export_filename(f"{f['band']}_{f['i']}_{q.get('layer') or q.get('view','gray')}",f,'png')
                self.send(render.render(q['token'],{k:v for k,v in q.items() if k!='token'}),'image/png',filename=name)
            elif p.path=='/api/reg':
                f=index.frame(q['token']);self.send(render.reg(q['token']),'text/plain; charset=utf-8',filename=export_filename(f"{f['band']}_{f['i']}",f,'reg'))
            elif p.path=='/api/mask':self.send(self.server.masks.metadata(q['token'],q['sid'],stored_only=q.get('gaia')=='1'))
            elif p.path=='/api/mask_image':
                f=index.frame(q['token']);name=export_filename(f"mask_image_{q['sid']}_{f['band']}_{q['view']}",f,'png')
                self.send(self.server.masks.image(q['token'],q['sid'],q['view'],stored_only=q.get('gaia')=='1'),'image/png',filename=name)
            else:self.send({'error':'not found'},status=404)
        except Exception as exc:
            logging.exception('request failed %s',p.path);self.send({'error':str(exc)},status=400)
    def do_POST(self):
        if self.path!='/api/reindex':self.send({'error':'not found'},status=404);return
        length=int(self.headers.get('Content-Length','0'))
        if length:self.rfile.read(min(length,4096))
        self.server.gaia.invalidate();self.server.index.ensure(force=True);self.send(self.server.index.status)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=str,default=os.environ.get('ROOT'));p.add_argument('--host',default=os.environ.get('HOST_ADDR','127.0.0.1'));p.add_argument('--port',type=int,default=int(os.environ['PORT']) if os.environ.get('PORT') else None)
    p.add_argument('--workers',type=int,default=int(os.environ.get('WORKERS','6')));p.add_argument('--cache-mb',type=int,default=int(os.environ.get('CACHE_MB','128')));p.add_argument('--reindex',action='store_true');p.add_argument('--index-only',action='store_true')
    p.add_argument('--pid-file',default=None)
    p.add_argument('--portal-port',type=int,default=int(os.environ.get('PORTAL_PORT','8800')))
    p.add_argument('--name',default=os.environ.get('BROWSER_NAME'))
    p.add_argument('--start-timeout',type=float,default=float(os.environ.get('START_TIMEOUT','30')))
    mode=p.add_mutually_exclusive_group();mode.add_argument('--background',action='store_true');mode.add_argument('--stop',action='store_true');mode.add_argument('--list',action='store_true')
    a=p.parse_args();logging.basicConfig(level=logging.INFO,format='%(asctime)s %(name)s %(levelname)s %(message)s')
    if a.index_only:a.background=False
    if a.port is not None and not 1<=a.port<=65535:p.error('--port must be 1..65535')
    if not 0<=a.portal_port<=65535:p.error('--portal-port must be 0..65535')
    if a.background or a.stop or a.list:
        try:manage_instance(a)
        except (ValueError,RuntimeError,OSError) as exc:p.exit(1,f'{exc}\n')
        return
    a.root=str(Path(a.root or DEFAULT_ROOT).expanduser().resolve());a.port=a.port or 8086
    if not Path(a.root).is_dir():p.error(f'Zarr root is not a directory: {a.root}')
    # Held throughout this process, so aliases and different ports cannot start
    # a second server/index builder for the same real Zarr root.
    STATE.mkdir(parents=True,exist_ok=True)
    root_lock=(STATE/f'.root_{hashlib.sha256(a.root.encode()).hexdigest()[:24]}.lock').open('a')
    try:fcntl.flock(root_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:p.exit(1,f'This Zarr already has a browser process: {a.root}; use start.sh to find its existing entry.\n')
    for row in running_instances():
        if row['root']!=a.root:continue
        try:request_json(row['host'],row['port'],'/api/status',timeout=.5)
        except Exception:continue
        p.exit(1,f'This Zarr already runs on port {row["port"]}, PID {row["pid"]}; use its existing entry.\n')
    from data import Index,digest
    from rendering import Renderer
    from masks import Masks
    from tilemap import TileMap
    from gaia_view import GaiaView
    index=Index(a.root,STATE/f'index_{digest(str(os.path.realpath(a.root)))}.sqlite');index.ensure(a.reindex)
    if a.index_only:
        while index.status['running']:time.sleep(.5)
        print(json.dumps(index.status,ensure_ascii=False));return
    server=ThreadingHTTPServer((a.host,a.port),Handler);server.daemon_threads=True
    a.pid_file=a.pid_file or str(STATE/f'server_{a.port}.pid')
    Path(a.pid_file).write_text(str(os.getpid())+'\n')
    server.index=index;server.renderer=Renderer(index,a.workers,a.cache_mb)
    server.gaia=GaiaView(index);server.gaia.ensure()
    server.masks=Masks(index)
    server.tilemap=TileMap(index)
    row=dict(pid=os.getpid(),port=a.port,root=a.root,host=a.host,pid_file=a.pid_file,log=str(STATE/f'server_{a.port}.log'))
    publish_instance(row,a.portal_port,a.name)
    logging.info('Browser http://%s:%s root=%s workers=%s cache=%sMB',a.host,a.port,a.root,a.workers,a.cache_mb)
    def terminate(signum,frame):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        server.server_close();cleanup_instance(row);root_lock.close()

if __name__=='__main__':main()
