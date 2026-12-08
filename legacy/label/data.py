"""Read-only CELLECT store access and a local, spatially joined SQLite index."""
from __future__ import annotations
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from functools import lru_cache
from pathlib import Path
import numpy as np
from astropy.io import fits
from astropy.wcs import WCS

HERE=Path(__file__).resolve().parent
DEFAULT_ROOT=Path('/data/czh23/analysis/2026-10/2026-10-23/training_zarr_cosmos2_gaia24/zarr')
CATEGORIES={'hsc_half':'HSC half coadd','hsc_noisy':'HSC noisy','cosmos':'COSMOS','abell':'Abell2744'}
log=logging.getLogger('zarr-browser')
CATALOG_LOCK=threading.Lock()

def digest(value):return hashlib.sha1(str(value).encode()).hexdigest()[:16]
def export_filename(base,frame,extension):
    category=frame.get('category','')
    dataset='HSC' if category.startswith('hsc') else {'cosmos':'COSMOS','abell':'Abell'}.get(category,category)
    region=re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]','_',str(frame.get('region') or 'unknown_region'))
    target='_Gaia_'+frame['target']['source_id'] if frame.get('gaia_crop') else ''
    return f'{base}{target}_{dataset}_{region}.{extension}'

def decode(a):return [bytes(r).split(b'\0',1)[0].decode('utf8',errors='replace') for r in a]

class Reader:
    """Read only the requested sample bytes, not an entire 20-tile dense chunk."""
    def __init__(self,path):
        self.root=Path(path);self.attrs=attrs(str(self.root));self._small={}
    def has_array(self,name):return (self.root/name/'.zarray').is_file()
    def meta(self,name):return json.loads((self.root/name/'.zarray').read_text())
    def read_first_axis(self,name,index):
        m=self.meta(name);shape=m['shape'];chunks=m['chunks'];index=int(index)
        if not 0<=index<shape[0]:raise IndexError(index)
        if m.get('compressor') or m.get('filters') or chunks[1:]!=shape[1:] or m.get('order','C')!='C':
            import zarr
            return np.asarray(zarr.open_group(str(self.root),mode='r')[name][index])
        n=int(np.prod(shape[1:],dtype=np.int64));dt=np.dtype(m['dtype'])
        file=self.root/name/('.'.join(map(str,[index//chunks[0],*([0]*(len(shape)-1))])))
        with file.open('rb') as f:
            f.seek((index%chunks[0])*n*dt.itemsize);b=f.read(n*dt.itemsize)
        if len(b)!=n*dt.itemsize:raise IOError(f'Incomplete Zarr chunk: {file}')
        return np.frombuffer(b,dtype=dt).reshape(shape[1:]).copy()
    def read_full_small(self,name):
        if name in self._small:return self._small[name]
        m=self.meta(name);shape=m['shape'];dt=np.dtype(m['dtype'])
        if 0 in shape:a=np.empty(shape,dtype=dt)
        elif m.get('compressor') or m.get('filters') or m['chunks']!=shape:
            import zarr
            a=np.asarray(zarr.open_group(str(self.root),mode='r')[name][:])
        else:a=np.fromfile(self.root/name/('.'.join('0' for _ in shape)),dtype=dt).reshape(shape)
        self._small[name]=a;return a

@lru_cache(maxsize=64)
def attrs(path):return json.loads((Path(path)/'.zattrs').read_text())

def stores_below(root):
    for directory,dirs,_ in os.walk(root):
        dirs[:]=sorted(d for d in dirs if not d.startswith('.'))
        for name in list(dirs):
            if name.endswith('.zarr'):
                dirs.remove(name);p=Path(directory)/name
                if (p/'.zattrs').exists():yield p

def category(a):
    d=a.get('dataset','');s=a.get('dataset_source','')
    if d=='hsc':return {'half_coadd':'hsc_half','noisy':'hsc_noisy'}.get(s)
    return d if d in ('cosmos','abell') else None

def sample_kind(a,i,name):
    for b in a.get('sample_blocks',[]):
        if b['start']<=i<b['start']+b['count']:return b.get('sample_kind','grid')
    return 'large_source' if ('large' in name or 'centered' in name) else 'grid'

class Index:
    def __init__(self,root,db):
        self.root=Path(root).expanduser().resolve();self.db=Path(db)
        self.status={'ready':False,'running':False,'stores':0,'samples':0,'errors':[]};self.lock=threading.Lock()
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30);c.row_factory=sqlite3.Row;return c
    def ensure(self,force=False):
        with self.lock:
            if self.status['running']:return
            if not force and self.db.exists():
                try:
                    with self.connect() as c:
                        m=dict(c.execute('SELECT key,value FROM metadata').fetchall())
                        if m.get('root')==str(self.root) and m.get('complete')=='1' and m.get('version')=='2':
                            self.status.update(ready=True,stores=int(m['stores']),samples=int(m['samples']),tiles=int(m['tiles']));return
                except sqlite3.Error:pass
            self.status.update(ready=False,running=True)
            threading.Thread(target=self.build,daemon=True,name='index-zarr').start()
    def build(self):
        start=time.monotonic();n=0;total=0;errors=[]
        try:
            paths=list(stores_below(self.root));self.status['stores_total']=len(paths)
            self.db.parent.mkdir(parents=True,exist_ok=True)
            with self.connect() as c:
                c.execute('PRAGMA journal_mode=WAL')
                c.executescript('''DROP TABLE IF EXISTS samples; DROP TABLE IF EXISTS stores; DROP TABLE IF EXISTS metadata;
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE stores(id TEXT PRIMARY KEY,path TEXT,category TEXT,proposal TEXT,pointing TEXT,region TEXT,variant TEXT,bands TEXT,n INTEGER);
                CREATE TABLE samples(tile TEXT,store TEXT,i INTEGER,band TEXT,bi INTEGER,x INTEGER,y INTEGER,w INTEGER,h INTEGER,kind TEXT,name TEXT);
                CREATE INDEX sample_tile ON samples(tile);
                CREATE INDEX sample_store ON samples(store);
                CREATE INDEX store_filter ON stores(category,proposal,pointing,region,variant);''')
                c.executemany('INSERT INTO metadata VALUES(?,?)',[('root',str(self.root)),('complete','0'),('version','2')]);c.commit()
                for p in paths:
                    try:
                        r=Reader(p);a=r.attrs;cat=category(a)
                        if cat is None:continue
                        proposal=str(a.get('proposal',''));point=str(a.get('pointing',a.get('tract','')))
                        reg=str(a.get('patch',a.get('parent_id',p.stem)));variant=str(a.get('group',''))
                        bands=a.get('bands',[]);sid=digest(str(p));m=r.meta('images');count=m['shape'][0];h,w=m['shape'][-2:]
                        xx=r.read_full_small('tile_x0');yy=r.read_full_small('tile_y0');names=decode(r.read_full_small('sample_names'))
                        c.execute('INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?)',(sid,str(p),cat,proposal,point,reg,variant,json.dumps(bands),count))
                        rows=[]
                        for i in range(count):
                            kind=sample_kind(a,i,names[i]);tile=digest((cat,proposal,point,reg,variant,kind,int(xx[i]),int(yy[i]),w,h))
                            for bi,band in enumerate(bands):rows.append((tile,sid,i,band,bi,int(xx[i]),int(yy[i]),w,h,kind,names[i]))
                        c.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?,?)',rows)
                        total+=count;n+=1
                        if n%100==0:
                            c.commit();self.status.update(stores=n,samples=total);log.info('indexing stores=%s/%s samples=%s',n,len(paths),total)
                    except Exception as exc:
                        errors.append({'store':str(p),'error':str(exc)});log.exception('index failed: %s',p)
                tiles=c.execute('SELECT COUNT(DISTINCT tile) FROM samples').fetchone()[0]
                c.executemany('INSERT OR REPLACE INTO metadata VALUES(?,?)',[(k,str(v)) for k,v in {'stores':n,'samples':total,'tiles':tiles,'complete':1}.items()]);c.commit()
            self.status.update(ready=True,running=False,stores=n,samples=total,tiles=tiles,errors=errors,seconds=round(time.monotonic()-start,2))
            log.info('index ready: %s',self.status)
        except Exception as exc:
            self.status.update(running=False,error=str(exc));log.exception('index build failed')
    def options(self):
        result={'root':str(self.root),'status':self.status.copy(),'categories':[]}
        if not self.status['ready']:return result
        with self.connect() as c:
            for cat,label in CATEGORIES.items():
                rows=[dict(r) for r in c.execute('SELECT proposal,pointing,region,variant,bands,n FROM stores WHERE category=? ORDER BY proposal,pointing,region,variant',(cat,))]
                result['categories'].append({'id':cat,'label':label,'stores':len(rows),'samples':sum(r['n'] for r in rows),'regions':rows})
        return result
    def page(self,q):
        gaia=q.get('gaia')=='1'
        if gaia:return self.gaia.crops.page(q)
        if gaia:q=dict(q,proposal='*',region='*',variant='*',pointing='*' if q.get('category')=='abell' else q.get('pointing','*'))
        where=['s.category=?'];args=[q.get('category','hsc_half')]
        if gaia:
            if q.get('category') not in ('cosmos','abell'):raise ValueError('Gaia 查看仅支持 COSMOS / Abell')
            where.extend(['p.w=512 AND p.h=512','p.tile IN (SELECT tile FROM gaia_frames)'])
        for key in ['proposal','pointing','region','variant']:
            if q.get(key,'') not in ('','*'):where.append('s.'+key+'=?');args.append(q[key])
        if q.get('kind','all')!='all':where.append('p.kind=?');args.append(q['kind'])
        if q.get('tiles'):
            selected=list(dict.fromkeys(t for t in q['tiles'].split(',') if re.fullmatch(r'[0-9a-f]{16}',t)))
            if not selected:raise ValueError('No valid selected tile IDs')
            if len(selected)>500:raise ValueError('索引图一次最多筛选 500 个位置，请缩小范围。')
            where.append('p.tile IN ('+','.join('?' for _ in selected)+')');args.extend(selected)
        search=q.get('search','').strip();search_note=''
        short=re.fullmatch(r'r0*(\d+)[_ ,]?c0*(\d+)',search,re.I)
        coordinate=re.fullmatch(r'\(?\s*([+-]?\d+(?:\.\d+)?)\s*[,， ]\s*([+-]?\d+(?:\.\d+)?)\s*\)?',search)
        labeled=re.fullmatch(r'x\s*[=:]?\s*([+-]?\d+(?:\.\d+)?)\s*[_ ,，;]\s*y\s*[=:]?\s*([+-]?\d+(?:\.\d+)?)',search,re.I)
        pair=coordinate or labeled
        if short and gaia:
            row,col=int(short[1]),int(short[2])
            with self.connect() as c:
                candidates=c.execute('SELECT p.*,s.path,s.category,s.region FROM samples p JOIN stores s ON p.store=s.id WHERE '+' AND '.join(where),args).fetchall()
            matches=[]
            for candidate in candidates:
                gi=grid_index(dict(candidate))
                if (gi['row'],gi['col'])==(row,col):matches.append(candidate['tile'])
            matches=list(dict.fromkeys(matches))
            where.append('p.tile IN ('+','.join('?' for _ in matches)+')' if matches else '0');args.extend(matches)
            search_note=f'Gaia 网格 r{row:02d} c{col:02d}：包含普通网格及中心归属该网格的大源特写；Abell r/c 为各 parent 内索引。'
        elif short and q.get('category','hsc_half')=='cosmos':
            row,col=int(short[1]),int(short[2])
            where.append("p.kind='grid' AND p.y=?*p.h AND p.x=?*p.w");args.extend([row,col])
            search_note=f'COSMOS 整幅 pointing 网格 r{row:02d} c{col:02d}（0 起算；512 像素网格对应 x={col*512}, y={row*512}）。'
        elif short:
            normalized=f'r{int(short[1]):02d}_c{int(short[2]):02d}'
            where.append('p.name LIKE ?');args.append('%'+normalized+'%')
            search_note='按小块名称中的区域局部 row/col 搜索（0 起算）。'
        elif pair:
            x,y=float(pair[1]),float(pair[2])
            # HSC stored positions include the LSST XY0 offset; users enter
            # patch-local coordinates, just as on the spatial index map.
            if q.get('category','hsc_half').startswith('hsc'):
                with self.connect() as c:
                    stores=c.execute('SELECT s.id,s.path FROM stores s WHERE '+' AND '.join(w for w in where if w.startswith('s.')),[q.get('category','hsc_half')]+[q[k] for k in ('proposal','pointing','region','variant') if q.get(k,'') not in ('','*')]).fetchall()
                clauses=[]
                for store in stores:
                    a=attrs(store['path']);_,h,_=fits_info(a['image_fits'])
                    xx=x-float(h.get('LTV1',0));yy=y-float(h.get('LTV2',0))
                    clauses.append('(p.store=? AND p.x<=? AND p.x+p.w>? AND p.y<=? AND p.y+p.h>?)');args.extend([store['id'],xx,xx,yy,yy])
                where.append('('+' OR '.join(clauses)+')' if clauses else '0')
                search_note=f'查找包含 patch 局部像素 ({x:g}, {y:g}) 的所有保留小块（0 起算）。'
            elif q.get('category')=='abell':
                # The map uses the shared full-field coordinate system while
                # Zarr stores positions relative to each parent.
                with self.connect() as c:
                    stores=c.execute('SELECT s.id,s.path FROM stores s WHERE '+' AND '.join(w for w in where if w.startswith('s.')),[q.get('category')]+[q[k] for k in ('proposal','pointing','region','variant') if q.get(k,'') not in ('','*')]).fetchall()
                clauses=[]
                for store in stores:
                    box=attrs(store['path'])['parent_bounds'];xx=x-box[0];yy=y-box[1]
                    clauses.append('(p.store=? AND p.x<=? AND p.x+p.w>? AND p.y<=? AND p.y+p.h>?)');args.extend([store['id'],xx,xx,yy,yy])
                where.append('('+' OR '.join(clauses)+')' if clauses else '0')
                search_note=f'查找包含 Abell 共同整场像素 ({x:g}, {y:g}) 的所有保留小块（0 起算）。'
            else:
                where.append('p.x<=? AND p.x+p.w>? AND p.y<=? AND p.y+p.h>?');args.extend([x,x,y,y])
                search_note=f'查找包含完整 pointing 像素 ({x:g}, {y:g}) 的所有保留小块（0 起算）。'
        elif search:
            where.append('(p.name LIKE ? OR CAST(p.x AS TEXT)=? OR CAST(p.y AS TEXT)=? OR CAST(p.i AS TEXT)=?)')
            args.extend(['%'+search.replace('*','%')+'%',search,search,search])
        joined=' FROM samples p JOIN stores s ON p.store=s.id WHERE '+' AND '.join(where)
        size=min(30,max(1,int(q.get('size',4))));page=max(0,int(q.get('page',0)))
        with self.connect() as c:
            count=c.execute('SELECT COUNT(DISTINCT p.tile)'+joined,args).fetchone()[0]
            tiles=c.execute('SELECT p.tile,MIN(p.x) x,MIN(p.y) y,MIN(p.kind) kind,MIN(s.region) region,MIN(s.pointing) pointing,MIN(s.proposal) proposal,MIN(s.variant) variant'+joined+' GROUP BY p.tile ORDER BY s.proposal,s.pointing,s.region,s.variant,p.kind,p.y,p.x LIMIT ? OFFSET ?',[*args,size,page*size]).fetchall()
            rows=[]
            for tile in tiles:
                bands=[dict(r) for r in c.execute('SELECT p.*,s.path,s.category,s.region,s.pointing,s.proposal,s.variant FROM samples p JOIN stores s ON s.id=p.store WHERE tile=? ORDER BY band,i',(tile['tile'],))]
                unique={}
                for b in bands:
                    b['token']=f'{b["store"]}:{b["i"]}:{b["bi"]}';unique.setdefault(b['band'],b)
                    if gaia:
                        b['gaia']=self.gaia.frame_stars(b);b['grid_index']=grid_index(b)
                item=dict(tile,frames=list(unique.values()))
                if gaia:item['grid_index']=item['frames'][0]['grid_index']
                rows.append(item)
        return {'total':count,'page':page,'size':size,'tiles':rows,'search_note':search_note}
    def frame(self,token):
        if token.startswith('gaia:'):return self.gaia.crops.frame(token)
        sid,i,bi=token.split(':');i=int(i);bi=int(bi)
        with self.connect() as c:
            row=c.execute('SELECT p.*,s.path,s.category,s.region,s.pointing,s.proposal,s.variant FROM samples p JOIN stores s ON s.id=p.store WHERE store=? AND i=? AND bi=?',(sid,i,bi)).fetchone()
        if row is None:raise KeyError('Unknown sample token')
        return dict(row)

def frame_reader(index,frame):
    return index.gaia.crops.reader(frame['token']) if frame.get('gaia_crop') else Reader(frame['path'])

def fits_info(path):
    with fits.open(path,memmap=False,lazy_load_hdus=True) as h:
        candidates=[i for i,v in enumerate(h) if len(getattr(v,'shape',()) or ())==2]
        if not candidates:raise ValueError('No 2D science image in FITS')
        i=next((j for j in candidates if h[j].name=='SCI'),candidates[0])
        head=h[0].header.copy();head.update(h[i].header)
        return i,head,h[i].shape

def raw_crop(frame,a):
    path=Path(a['image_fits'])
    i,head,shape=fits_info(str(path))
    ox=int(round(-float(head.get('LTV1',0))));oy=int(round(-float(head.get('LTV2',0))))
    x,y=frame['x']-ox,frame['y']-oy;w,h=frame['w'],frame['h']
    arr=np.full((h,w),np.nan,np.float32)
    xa,ya=max(0,x),max(0,y);xb,yb=min(shape[1],x+w),min(shape[0],y+h)
    if xa<xb and ya<yb:
        with fits.open(path,memmap=False,lazy_load_hdus=True) as hd:
            arr[ya-y:yb-y,xa-x:xb-x]=np.asarray(hd[i].section[ya:yb,xa:xb],np.float32)
    if frame.get('category')=='abell' and (x<0 or y<0 or x+w>shape[1] or y+h>shape[0]):
        # Packed, independently centered stamps can cross the saved parent.
        # Preserve its pixels exactly; sample only the missing exterior from
        # the full half-coadd onto the same target WCS (finite-normalized bilinear).
        original=Path(str(head.get('ORIGFILE','')))
        if original.is_file():
            from scipy.ndimage import map_coordinates
            ni,nh,nshape=fits_info(str(original));target=WCS(head).celestial;native=WCS(nh).celestial
            yy,xx=np.mgrid[:h,:w];gx,gy=xx+x,yy+y
            outside=(gx<0)|(gy<0)|(gx>=shape[1])|(gy>=shape[0])
            ra,dec=target.pixel_to_world_values(gx,gy);px,py=native.world_to_pixel_values(ra,dec)
            good=np.isfinite(px)&np.isfinite(py)&(px>=0)&(py>=0)&(px<nshape[1])&(py<nshape[0])
            use=good&outside
            if use.any():
                bx=max(0,int(np.floor(px[use].min()))-2);by=max(0,int(np.floor(py[use].min()))-2)
                ex=min(nshape[1],int(np.ceil(px[use].max()))+3);ey=min(nshape[0],int(np.ceil(py[use].max()))+3)
                with fits.open(original,memmap=False,lazy_load_hdus=True) as hd:cut=np.array(hd[ni].section[by:ey,bx:ex],np.float32)
                valid=np.isfinite(cut);coords=[py[use]-by,px[use]-bx]
                num=map_coordinates(np.where(valid,cut,0),coords,order=1,mode='constant',cval=0,prefilter=False)
                den=map_coordinates(valid.astype(np.float32),coords,order=1,mode='constant',cval=0,prefilter=False)
                arr[use]=np.divide(num,den,out=np.full_like(num,np.nan),where=den>1e-6)
    return arr,head,(x,y),str(path)

def wcs_and_origin(frame,a):
    if a.get('sky_wcs_header'):
        head=fits.Header.fromstring(a['sky_wcs_header'],sep='\n')
    else:_,head,_=fits_info(a['image_fits'])
    ox=int(round(-float(head.get('LTV1',0))));oy=int(round(-float(head.get('LTV2',0))))
    return WCS(head).celestial,(frame['x']-ox,frame['y']-oy)

def grid_index(frame):
    """Stored grids use their origin; centered stamps use their center's cell.

    Abell's stride-overlap cells have deterministic ownership: use the largest
    grid origin <= the center, clipped to the actual edge-aligned grid.
    """
    from preprocessing.utils.inputs import edge_aligned_starts
    a=attrs(frame['path']);size=int(a.get('tile_size',512));kind=frame['kind']
    x=frame['x']+(frame['w']/2 if kind!='grid' else 0)
    y=frame['y']+(frame['h']/2 if kind!='grid' else 0)
    if frame['category']=='cosmos':
        row,col=int(np.floor(y/size)),int(np.floor(x/size))
        return dict(row=row,col=col,label=f'r{row:02d} c{col:02d}',region=frame['region'],centered=kind!='grid')
    box=a['parent_bounds'];stride=int(a.get('stride',size))
    xs=edge_aligned_starts(box[2]-box[0],size,stride);ys=edge_aligned_starts(box[3]-box[1],size,stride)
    col=int(np.clip(np.searchsorted(xs,x,side='right')-1,0,len(xs)-1));row=int(np.clip(np.searchsorted(ys,y,side='right')-1,0,len(ys)-1))
    return dict(row=row,col=col,label=f'{frame["region"]} r{row:02d} c{col:02d}',region=frame['region'],centered=kind!='grid')

@lru_cache(maxsize=12)
def _catalog_centers_cached(path,system):
    """Catalog centers only; does not rerun classification, SNR or deblending."""
    with fits.open(path,memmap=True) as h:
        t=h[1].data;names=set(t.names)
        def col(*keys):
            for k in keys:
                if k in names:return np.array(t[k])
            raise KeyError(f'No column among {keys} in {path}')
        ids=col('id','ID','NUMBER','number')
        if system=='hsc':
            x=col('base_SdssCentroid_x');y=col('base_SdssCentroid_y');keep=col('deblend_nChild')==0
            fmap={str(h[1].header[k]):int(k[5:])-1 for k in h[1].header if k.startswith('TFLAG')}
            for key in ('merge_peak_sky','merge_footprint_sky'):
                if key in fmap:keep &= ~np.asarray(t['flags'][:,fmap[key]],bool)
            return ids[keep],x[keep],y[keep]
        ra=col('ra','RA','ALPHA_J2000','alpha_j2000');dec=col('dec','DEC','DELTA_J2000','delta_j2000')
        return ids,ra,dec

def catalog_centers(path,system):
    # Avoid concurrent first-use requests loading the same large catalog repeatedly.
    with CATALOG_LOCK:return _catalog_centers_cached(path,system)

def ignore_centers(frame,a,pu,kept):
    """Only mark catalog centers explicitly covered by stored ignore class 3/7."""
    if frame['category'].startswith('hsc'):
        ref=Path(a['reference_fits']);path=ref.with_name(ref.name.replace('calexp-','meas-'));system='hsc'
    else:path=Path(a.get('source_catalog') or a.get('reference_catalog') or '');system='sky'
    if not path.is_file():return [],'没有可用的原始源星表；Zarr 未保存完整 ignore ID。'
    ids,x,y=catalog_centers(str(path),system)
    if system=='hsc':x=x-frame['x'];y=y-frame['y']
    else:
        w,origin=wcs_and_origin(frame,a)
        # Restrict the large sky catalog before projecting to pixel coordinates.
        ra0,dec0=w.pixel_to_world_values(origin[0]+frame['w']/2,origin[1]+frame['h']/2)
        radius=max(frame['w'],frame['h'])*abs(float(np.linalg.det(w.pixel_scale_matrix)))**.5*2
        pick=(np.abs(((x-ra0+180)%360)-180)*np.cos(np.deg2rad(dec0))<radius)&(np.abs(y-dec0)<radius)
        ids=ids[pick];x,y=w.world_to_pixel_values(x[pick],y[pick]);x=x-origin[0];y=y-origin[1]
    inside=np.isfinite(x)&np.isfinite(y)&(x>=0)&(y>=0)&(x<frame['w'])&(y<frame['h'])
    result=[]
    for sid,cx,cy in zip(ids[inside],x[inside],y[inside]):
        cls=int(pu[min(frame['h']-1,int(np.floor(cy+.5))),min(frame['w']-1,int(np.floor(cx+.5)))])
        if cls in (3,7) and str(int(sid)) not in kept:
            result.append({'source_id':str(int(sid)),'x':float(cx),'y':float(cy),'class_id':cls,'reason':'catalog_center_in_stored_dense_ignore'})
    return result,'红叉＝原始星表中心落在已保存 dense ignore(3/7) 中，且不在监督源表；被高优先级区域覆盖的 ignore 无法由 Zarr 完整恢复。'
