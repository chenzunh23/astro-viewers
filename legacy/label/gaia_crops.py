"""Gaia-centered display windows; copy labels from stored Zarr pixels only."""
from __future__ import annotations
import json
import re
import threading
from functools import lru_cache
import numpy as np
from data import Reader,attrs,digest,grid_index


def global_origin(frame):
    shift=attrs(frame['path'])['parent_bounds'][:2] if frame['category']=='abell' else (0,0)
    return frame['x']+shift[0],frame['y']+shift[1]


class GaiaCrops:
    def __init__(self,gaia):
        self.gaia=gaia;self.index=gaia.index;self.frames={};self.tiles={};self.ready=False;self.lock=threading.RLock()

    def clear(self):
        with self.lock:
            self.ready=False;self.frames.clear();self.tiles.clear();self.candidates.cache_clear();self.reader.cache_clear()

    def ensure(self):
        with self.lock:
            if self.ready:return
            with self.index.connect() as c:
                rows=c.execute('''SELECT p.*,s.path,s.category,s.proposal,s.pointing,s.region,s.variant,g.stars
                    FROM gaia_frames g JOIN samples p ON p.store=g.store AND p.i=g.i AND p.bi=g.bi
                    JOIN stores s ON s.id=p.store''').fetchall()
                parents=c.execute('''SELECT g.*,s.path,s.category,s.proposal,s.pointing,s.region,s.variant
                    FROM gaia_parents g JOIN stores s ON s.id=g.store ORDER BY s.category,s.pointing,g.band,s.region''').fetchall()
            faint={};chosen={}
            for row in rows:
                f=dict(row);stars=json.loads(f.pop('stars'))
                for star in stars:
                    if star['RP'] is not None and star['RP']<=18:continue
                    key=(f['category'],f['proposal'],f['pointing'],star['source_id'])
                    score=(f['kind']!='grid',(star['x']-255.5)**2+(star['y']-255.5)**2,f['store'],f['i'])
                    if key not in faint or score<faint[key][0]:faint[key]=(score,f,star)
            for parent in parents:
                p=dict(parent);stars=json.loads(p.pop('stars'));a=attrs(p['path']);box=a['parent_bounds']
                # Parent x/y are in the same stored coordinate system as samples.
                shift=box[:2] if p['category']=='abell' else (0,0)
                candidates=self.candidates(p['category'],p['proposal'],p['pointing'],p['band'])
                for star in stars:
                    if star['RP'] is None or star['RP']>18:continue
                    gx=p['x']+star['x']+shift[0];gy=p['y']+star['y']+shift[1]
                    candidates_here=[f for f in candidates if f['store']==p['store'] and f['bi']==p['bi']]
                    if candidates_here:
                        anchor=min(candidates_here,key=lambda f:((f['gx']+255.5-gx)**2+(f['gy']+255.5-gy)**2,f['kind']!='grid',f['i']))
                    else:
                        anchor=dict(p,i=0,w=512,h=512,kind='grid',name='no_saved_training_sample')
                        anchor['tile']=digest(('no-saved-grid',p['store'],p['bi']))
                    local=dict(star,x=p['x']+star['x']-anchor['x'],y=p['y']+star['y']-anchor['y'])
                    key=(p['category'],p['proposal'],p['pointing'],star['source_id'],p['band'])
                    score=((local['x']-255.5)**2+(local['y']-255.5)**2,anchor['kind']!='grid',anchor['store'],anchor['i'])
                    if key not in chosen or score<chosen[key][0]:chosen[key]=(score,anchor,local)
            for key,(_,anchor,star) in chosen.items():
                category,proposal,pointing,sid,band=key
                # Integer crop: preserve science/label pixels, center error <=0.5 px.
                x=int(np.floor(anchor['x']+star['x']-255.5+.5));y=int(np.floor(anchor['y']+star['y']-255.5+.5))
                tile=digest(('gaia-centered',category,proposal,pointing,sid));token='gaia:'+digest((tile,band))
                f=dict(anchor,x=x,y=y,i=0,bi=0,kind='large_source',gaia_crop=True,tile=tile,token=token,
                       name=f'Gaia_{sid}_centered_{band}',anchor=anchor,
                       target=dict(star,x=anchor['x']+star['x']-x,y=anchor['y']+star['y']-y))
                f['grid_index']=grid_index(f)
                self.frames[token]=f;self.tiles.setdefault(tile,[]).append(f)
            selected_grids={}
            # Greedy cover: one stored tile can show several faint Gaia objects.
            # Prefer ordinary grids when a source has any; only use existing
            # large-source samples for objects that have no ordinary grid.
            grid_objects={key for key,(_,f,_) in faint.items() if f['kind']=='grid'}
            coverage={};distance={}
            for row in rows:
                r=dict(row)
                for star in json.loads(r['stars']):
                    if star['RP'] is not None and star['RP']<=18:continue
                    key=(r['category'],r['proposal'],r['pointing'],star['source_id'])
                    if key in grid_objects and r['kind']!='grid':continue
                    coverage.setdefault(r['tile'],set()).add(key)
                    d=(star['x']-255.5)**2+(star['y']-255.5)**2
                    dk=(r['tile'],key);distance[dk]=min(distance.get(dk,float('inf')),d)
            uncovered=set(faint)
            while uncovered:
                options=[(tile,keys&uncovered) for tile,keys in coverage.items() if keys&uncovered]
                if not options:raise ValueError('Faint Gaia coverage is incomplete')
                tile,keys=min(options,key=lambda pair:(-len(pair[1]),sum(distance[pair[0],key] for key in pair[1])/len(pair[1]),pair[0]))
                selected_grids[tile]={key[3] for key in keys};uncovered-=keys
                coverage.pop(tile)
            with self.index.connect() as c:
                for tile,ids in selected_grids.items():
                    rows=c.execute('''SELECT p.*,s.path,s.category,s.proposal,s.pointing,s.region,s.variant
                        FROM samples p JOIN stores s ON s.id=p.store WHERE p.tile=? ORDER BY p.band''',(tile,)).fetchall()
                    group=[];bands=set()
                    for row in rows:
                        f=dict(row)
                        if f['band'] in bands:continue
                        bands.add(f['band']);f.update(token=f"{f['store']}:{f['i']}:{f['bi']}",gaia_grid=True,gaia_selection_ids=sorted(ids))
                        f['grid_index']=grid_index(f);group.append(f)
                    if group:self.tiles[tile]=group
            self.ready=True
            self.gaia.status.update(centered=True,centered_tiles=len(self.tiles)-len(selected_grids),centered_frames=len(self.frames),
                                    zarr_tiles=len(selected_grids),zarr_frames=sum(len(self.tiles[t]) for t in selected_grids),
                                    view_tiles=len(self.tiles),view_frames=sum(map(len,self.tiles.values())))

    def frame(self,token):
        self.ensure()
        if token not in self.frames:raise KeyError('Unknown Gaia-centered window')
        return dict(self.frames[token])

    def matching(self,q):
        self.ensure();category=q.get('category','cosmos');pointing=q.get('pointing','*')
        if category not in ('cosmos','abell'):raise ValueError('Gaia 查看仅支持 COSMOS / Abell')
        selected=set(q.get('tiles','').split(',')) if q.get('tiles') else None
        search=q.get('search','').strip();rc=re.fullmatch(r'r0*(\d+)[_ ,]?c0*(\d+)',search,re.I)
        xy=re.fullmatch(r'(?:x\s*[=:]?\s*)?([+-]?\d+(?:\.\d+)?)\s*[_ ,，;]\s*(?:y\s*[=:]?\s*)?([+-]?\d+(?:\.\d+)?)',search,re.I)
        result=[]
        for tile,frames in self.tiles.items():
            f=frames[0]
            if f['category']!=category or category=='cosmos' and pointing not in ('','*',f['pointing']):continue
            if selected is not None and tile not in selected:continue
            if q.get('kind','all') not in ('','all',f['kind']):continue
            if rc and not any((r['grid_index']['row'],r['grid_index']['col'])==(int(rc[1]),int(rc[2])) for r in frames):continue
            if xy:
                x,y=map(float,xy.groups())
                if not any((lambda o:o[0]<=x<o[0]+512 and o[1]<=y<o[1]+512)(global_origin(r)) for r in frames):continue
            elif search and not rc and not any(search.lower() in (r['name']+' '+r.get('target',{}).get('source_id','')+' '+' '.join(r.get('gaia_selection_ids',[]))).lower() for r in frames):continue
            result.append((tile,frames))
        return sorted(result,key=lambda p:(p[1][0]['proposal'],p[1][0]['pointing'],*global_origin(p[1][0])[::-1],p[0]))

    def page(self,q):
        matches=self.matching(q);size=min(30,max(1,int(q.get('size',4))));page=max(0,int(q.get('page',0)));tiles=[]
        for tile,rows in matches[page*size:(page+1)*size]:
            frames=[]
            for f in sorted(rows,key=lambda f:f['band']):
                f=dict(f);f['gaia']=self.gaia.frame_stars(f);frames.append(f)
            f=frames[0]
            tiles.append(dict(tile=tile,x=f['x'],y=f['y'],kind=f['kind'],region=f['region'],pointing=f['pointing'],
                              proposal=f['proposal'],variant=f['variant'],grid_index=f['grid_index'],target=f.get('target'),frames=frames))
        return dict(total=len(matches),page=page,size=size,tiles=tiles,
                    search_note='RP≤18：居中特写；其余 Gaia：原 Zarr 小块，同一块只显示一次。亮星按父 FITS 范围索引，标签缺口不推断为背景。')

    @lru_cache(maxsize=64)
    def candidates(self,category,proposal,pointing,band):
        with self.index.connect() as c:
            rows=c.execute('''SELECT p.*,s.path,s.category,s.proposal,s.pointing,s.region,s.variant
                FROM samples p JOIN stores s ON s.id=p.store
                WHERE s.category=? AND s.proposal=? AND s.pointing=? AND p.band=? AND p.w=512 AND p.h=512''',
                (category,proposal,pointing,band)).fetchall()
        out=[]
        for row in rows:
            f=dict(row);f['gx'],f['gy']=global_origin(f);out.append(f)
        return out

    @lru_cache(maxsize=8)
    def reader(self,token):return CropReader(self,self.frame(token))

    def locate(self,tile):
        self.ensure()
        if tile not in self.tiles:return None
        f=self.tiles[tile][0]
        return dict(tile=tile,query={k:f[k] for k in ('category','proposal','pointing','region','variant','kind')},page=0,ordinal=1,x=f['x'],y=f['y'])

    def tilemap(self,q):
        matches=self.matching(dict(q,search='',tiles=''));category=q['category']
        with self.index.connect() as c:
            stores=[dict(r) for r in c.execute('SELECT * FROM stores WHERE category=?',(category,))
                    if category=='abell' or q.get('pointing','*') in ('*','',r['pointing'])]
        parents={};bands=set()
        for store in stores:
            a=attrs(store['path']);box=list(map(int,a['parent_bounds']));bands.update(json.loads(store['bands']))
            parents.setdefault(store['region'],dict(region=store['region'],bounds=box))
        cells=[]
        for tile,frames in matches:
            f=frames[0];x,y=global_origin(f);gi=f['grid_index']
            member=dict(f,bands=sorted(r['band'] for r in frames),row=gi['row'],col=gi['col'])
            cells.append(dict(id=str(len(cells)),x=x,y=y,w=512,h=512,kind=f['kind'],row=gi['row'],col=gi['col'],
                              regions=sorted(set(r['region'] for r in frames)),members=[member],marker_size=512))
        boxes=[p['bounds'] for p in parents.values()]+[[c['x'],c['y'],c['x']+512,c['y']+512] for c in cells]
        return dict(scope={k:q.get(k,'*') for k in ('category','proposal','pointing','region','variant')},bands=sorted(bands),
                    parents=list(parents.values()),bounds=[min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)],
                    cells=cells,coordinate_note='菱形为亮星居中特写或已有大源小块，方形为其余 Gaia 所在的原 Zarr 网格；亮星特写 r/c 使用中心所在的原 Zarr 网格。',
                    missing_note='标签仅读取并拼接已有 Zarr；未保存的标签区域保留缺口，不重新生成标签。',
                    counts=dict(spatial_cells=len(cells),retained_cells=len(cells),tile_records=len(cells)))


class CropReader:
    """Reader facade for one centered window, retaining pixel provenance."""
    def __init__(self,crops,frame):
        self.frame=frame;self.attrs=attrs(frame['path']);self._arrays={};self._small=None;self.lock=threading.RLock()
        self.fallback=Reader(frame['path'])
        x,y=global_origin(frame);self.origin=(x,y)
        candidates=[f for f in crops.candidates(frame['category'],frame['proposal'],frame['pointing'],frame['band'])
                    if f['gx']<x+512 and f['gx']+512>x and f['gy']<y+512 and f['gy']+512>y]
        anchor=frame['anchor']
        candidates.sort(key=lambda f:(not (f['store']==anchor['store'] and f['i']==anchor['i'] and f['bi']==anchor['bi']),
                                      f['kind']!='grid',(f['gx']+256-x-256)**2+(f['gy']+256-y-256)**2,f['store'],f['i']))
        self.owner=np.full((512,512),-1,np.int16);self.parts=[]
        for f in candidates:
            xa,ya,xb,yb=max(x,f['gx']),max(y,f['gy']),min(x+512,f['gx']+512),min(y+512,f['gy']+512)
            dst=(slice(ya-y,yb-y),slice(xa-x,xb-x));src=(slice(ya-f['gy'],yb-f['gy']),slice(xa-f['gx'],xb-f['gx']))
            ownership=self.owner[dst];take=ownership<0
            if not take.any():continue
            j=len(self.parts);ownership[take]=j
            self.parts.append(dict(frame=f,reader=Reader(f['path']),dst=dst,src=src))

    def has_array(self,name):
        if name.startswith(('shape_source_','source_','strict_center_only_')):return name in self.small()
        # Overlaps are assembled per requested source by instance_mask().
        if name.startswith('segmentation_overlap_'):return False
        return self.fallback.has_array(name)

    def read_first_axis(self,name,index):
        if index!=0:raise IndexError(index)
        with self.lock:
            if name in self._arrays:return self._arrays[name]
            meta=self.fallback.meta(name)
            shape=meta['shape'][2:-2]+[512,512];dtype=np.dtype(meta['dtype']);fill=np.nan if name=='images' else 0
            out=np.full(shape,fill,dtype=dtype)
            for j,p in enumerate(self.parts):
                r=p['reader'];f=p['frame']
                if not r.has_array(name):continue
                cut=r.read_first_axis(name,f['i'])[f['bi']][(...,*p['src'])]
                dst=out[(...,*p['dst'])];take=self.owner[p['dst']]==j
                np.copyto(dst,cut,where=take)
            result=out[None];self._arrays[name]=result;return result

    def rows(self,which):
        from eval.eval_utils import source_rows_from_zarr,centers_from_zarr,strict_centers_from_zarr
        fn={'shape':source_rows_from_zarr,'center':centers_from_zarr,'strict':strict_centers_from_zarr}[which]
        rows={};x,y=self.origin
        for j,p in enumerate(self.parts):
            f=p['frame']
            for row in fn(p['reader'],f['i'],f['bi']):
                xx=row['x']+f['gx']-x;yy=row['y']+f['gy']-y
                if not (0<=xx<512 and 0<=yy<512):continue
                ix,iy=np.clip(np.rint([xx,yy]).astype(int),0,511)
                if self.owner[iy,ix]!=j:continue
                key=int(row['source_id'])
                if key<=0:key=(key,round(xx,3),round(yy,3))
                rows.setdefault(key,dict(row,x=xx,y=yy))
        return list(rows.values())

    def small(self):
        with self.lock:
            if self._small is not None:return self._small
            out={}
            for prefix,which in [('shape_source','shape'),('source','center'),('strict_center_only','strict')]:
                rows=self.rows(which);n=len(rows)
                out[prefix+'_offsets']=np.array([[0,n]],np.int64)
                out[prefix+'_centers']=np.array([[r['x'],r['y']] for r in rows],np.float32).reshape(-1,2)
                out[prefix+'_ids']=np.array([r['source_id'] for r in rows],np.int64)
                if which=='shape':
                    out[prefix+'_values']=np.array([[r['major'],r['minor'],r['theta']] for r in rows],np.float32).reshape(-1,3)
                    out[prefix+'_classes']=np.array([r['class_id'] for r in rows],np.uint8)
            self._small=out;return out

    def read_full_small(self,name):return self.small()[name]

    def instance_mask(self,sid):
        from masks import stored_payload
        out=np.zeros((512,512),bool)
        for j,p in enumerate(self.parts):
            payload=stored_payload(p['frame'],p['reader'],sid,include_science=False)
            if payload['available']:
                dst=out[p['dst']];take=self.owner[p['dst']]==j
                np.copyto(dst,payload['processed'][p['src']],where=take)
        return out

    def provenance(self):
        return dict(covered_pixels=int((self.owner>=0).sum()),total_pixels=512**2,
                    missing_pixels=int((self.owner<0).sum()),
                    parts=[dict(token=f"{p['frame']['store']}:{p['frame']['i']}:{p['frame']['bi']}",
                                store=p['frame']['path'],region=p['frame']['region'],kind=p['frame']['kind'],
                                copied_pixels=int((self.owner==j).sum())) for j,p in enumerate(self.parts)])
