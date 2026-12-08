"""Gaia DR3 positions joined to existing 512-pixel Zarr samples only.

The catalog provides positions/photometry, never training labels. No stellar
purity cut: Gaia galaxies, missing astrometry and all objects in a tile remain.
"""
from __future__ import annotations
import json
import logging
import threading
import time
import warnings
import sys
from functools import lru_cache
from pathlib import Path
import numpy as np
from astropy.io import fits
from astropy.table import Table
from astropy.wcs import WCS
from data import attrs,digest,fits_info,wcs_and_origin
import os
CELLECT_ROOT=Path(os.environ.get('CELLECT_ROOT',str(Path(__file__).resolve().parents[3])))
sys.path.insert(0,str(CELLECT_ROOT))
from preprocessing.utils.gaia import propagated_gaia_radec,observation_time

log=logging.getLogger('gaia-view')
CATALOGS={'cosmos':CELLECT_ROOT/'output/gaia_dr3_cosmos_full.fits',
          'abell':CELLECT_ROOT/'output/gaia_dr3_abell2744.fits'}
VERSION='gaia-dr3-all-objects-parent-footprints-v3'

def finite(value):
    value=float(value)
    return value if np.isfinite(value) else None

class GaiaView:
    def __init__(self,index):
        self.index=index;index.gaia=self;self.lock=threading.RLock();self.force=False
        self.status={'ready':False,'running':False,'stores':0,'frames':0,'tiles':0,
                     'selection_mode':'mixed','magnitude_limit':None,'centered_rp_max':18}
        from gaia_crops import GaiaCrops
        self.crops=GaiaCrops(self)

    @lru_cache(maxsize=2)
    def catalog(self,category):
        t=Table.read(CATALOGS[category]);t['ref_epoch']=2016.
        return t

    @lru_cache(maxsize=256)
    def moved(self,category,epoch):
        from astropy.time import Time
        # Astrometry helper may update arrays in place: isolate its input.
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            ra,dec,_=propagated_gaia_radec(self.catalog(category).copy(),None if epoch is None else Time(epoch,format='mjd'))
        return ra,dec

    @lru_cache(maxsize=256)
    def projected(self,path,category,x0,y0,x1,y1):
        a=attrs(path)
        h=fits.Header.fromstring(a['sky_wcs_header'],sep='\n') if a.get('sky_wcs_header') else fits_info(a['image_fits'])[1]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore');w=WCS(h).celestial
        obstime=observation_time(h);epoch=None if obstime is None else float(obstime.mjd)
        ra,dec=self.moved(category,epoch);t=self.catalog(category)
        cx=np.array([x0,x1,x0,x1]);cy=np.array([y0,y0,y1,y1])
        rr,dd=w.pixel_to_world_values(cx,cy);ra0=float(rr[0])
        rel=(ra-ra0+180)%360-180;edge=(rr-ra0+180)%360-180
        # Cut on propagated coordinates before pixel projection. No purity cut.
        pick=np.isfinite(ra+dec)&(rel>=edge.min()-.001)&(rel<=edge.max()+.001)&(dec>=dd.min()-.001)&(dec<=dd.max()+.001)
        ii=np.flatnonzero(pick);x,y=w.world_to_pixel_values(ra[ii],dec[ii])
        return ii,np.asarray(x),np.asarray(y)

    def stars(self,frame):
        if frame['category'] not in CATALOGS:return []
        a=attrs(frame['path']);_,origin=wcs_and_origin(frame,a)
        x0,y0=origin;x1,y1=x0+frame['w'],y0+frame['h']
        ii,x,y=self.projected(frame['path'],frame['category'],x0,y0,x1,y1)
        keep=np.isfinite(x+y)&(x>=x0)&(x<x1)&(y>=y0)&(y<y1)
        return self.pixel_rows(frame['category'],ii,x,y,keep,x0,y0)

    def pixel_rows(self,category,ii,x,y,keep,x0,y0):
        t=self.catalog(category);out=[]
        for j in np.flatnonzero(keep):
            k=ii[j];g=finite(t['phot_g_mean_mag'][k]);rp=finite(t['phot_rp_mean_mag'][k])
            out.append({'source_id':str(int(t['source_id'][k])),'G':g,'RP':rp,
                        'x':float(x[j]-x0),'y':float(y[j]-y0),
                        'selected':True})
        return sorted(out,key=lambda r:(r['RP'] is None,r['RP'] if r['RP'] is not None else 99,r['source_id']))

    def signature(self):
        with self.index.connect() as c:
            m=dict(c.execute('SELECT key,value FROM metadata'))
        return digest((VERSION,str(self.index.root),m.get('stores'),m.get('samples'),m.get('tiles'),
                       [(k,str(p),p.stat().st_size,p.stat().st_mtime_ns) for k,p in CATALOGS.items()]))

    def invalidate(self):
        with self.lock:self.status['ready']=False;self.force=True;self.projected.cache_clear();self.moved.cache_clear();self.catalog.cache_clear();self.crops.clear()

    def ensure(self):
        with self.lock:
            if self.status['ready']:self.crops.ensure();return
            if self.status['running'] or not self.index.status['ready']:return
            signature=self.signature()
            if not self.force:
                try:
                    with self.index.connect() as c:
                        m=dict(c.execute('SELECT key,value FROM gaia_metadata'))
                    if m.get('signature')==signature:
                        self.status.update(ready=True,stores=int(m['stores']),frames=int(m['frames']),tiles=int(m['tiles']));self.crops.ensure();return
                except Exception:pass
            self.status.update(ready=False,running=True,error=None,stores=0,frames=0)
            threading.Thread(target=self.build,args=(signature,),daemon=True,name='gaia-zarr-index').start()

    def build(self,signature):
        start=time.monotonic();frames=0;processed=0;records=[];parents=[]
        try:
            with self.index.connect() as c:
                stores=[dict(r) for r in c.execute("SELECT * FROM stores WHERE category IN ('cosmos','abell') ORDER BY category,pointing,region,id")]
                self.status['stores_total']=len(stores)
                for store in stores:
                    samples=[dict(r) for r in c.execute('SELECT * FROM samples WHERE store=? AND w=512 AND h=512',(store['id'],))]
                    # Parent FITS footprints include bright stars even when
                    # every training grid at their center was rejected.
                    a=attrs(store['path']);box=a['parent_bounds']
                    px,py=box[:2] if store['category']=='cosmos' else (0,0)
                    _,origin=wcs_and_origin(dict(x=px,y=py),a);dx=origin[0]-px;dy=origin[1]-py
                    x0,y0=px+dx,py+dy;x1=x0+box[2]-box[0];y1=y0+box[3]-box[1]
                    extent=(min([x0]+[r['x']+dx for r in samples]),min([y0]+[r['y']+dy for r in samples]),
                            max([x1]+[r['x']+r['w']+dx for r in samples]),max([y1]+[r['y']+r['h']+dy for r in samples]))
                    ii,x,y=self.projected(store['path'],store['category'],*extent)
                    keep=np.isfinite(x+y)&(x>=x0)&(x<x1)&(y>=y0)&(y<y1)
                    parent_stars=self.pixel_rows(store['category'],ii,x,y,keep,x0,y0)
                    for bi,band in enumerate(json.loads(store['bands'])):
                        parents.append((store['id'],bi,band,px,py,json.dumps(parent_stars,allow_nan=False)))
                    if samples:
                        for sample in samples:
                            sx,sy=sample['x']+dx,sample['y']+dy
                            use=np.isfinite(x+y)&(x>=sx)&(x<sx+512)&(y>=sy)&(y<sy+512)
                            stars=self.pixel_rows(store['category'],ii,x,y,use,sx,sy)
                            if stars:
                                stars.sort(key=lambda r:(r['RP'] is None,r['RP'] if r['RP'] is not None else 99,r['source_id']))
                                records.append((sample['store'],sample['i'],sample['bi'],sample['tile'],json.dumps(stars,allow_nan=False)))
                                frames+=1
                    processed+=1
                    if processed%100==0:self.status.update(stores=processed,frames=frames);log.info('Gaia index %s/%s stores; %s frames',processed,len(stores),frames)
                # Publish atomically: normal browser queries remain available.
                c.executescript('DROP TABLE IF EXISTS gaia_frames_new; CREATE TABLE gaia_frames_new(store TEXT,i INTEGER,bi INTEGER,tile TEXT,stars TEXT,PRIMARY KEY(store,i,bi));')
                c.executemany('INSERT INTO gaia_frames_new VALUES(?,?,?,?,?)',records)
                c.execute('DROP TABLE IF EXISTS gaia_parents_new')
                c.execute('CREATE TABLE gaia_parents_new(store TEXT,bi INTEGER,band TEXT,x INTEGER,y INTEGER,stars TEXT,PRIMARY KEY(store,bi))')
                c.executemany('INSERT INTO gaia_parents_new VALUES(?,?,?,?,?,?)',parents)
                c.execute('DROP TABLE IF EXISTS gaia_frames');c.execute('ALTER TABLE gaia_frames_new RENAME TO gaia_frames')
                c.execute('DROP TABLE IF EXISTS gaia_parents');c.execute('ALTER TABLE gaia_parents_new RENAME TO gaia_parents')
                c.execute('CREATE INDEX gaia_tile ON gaia_frames(tile)')
                c.execute('CREATE TABLE IF NOT EXISTS gaia_metadata(key TEXT PRIMARY KEY,value TEXT)')
                tiles=c.execute('SELECT COUNT(DISTINCT tile) FROM gaia_frames').fetchone()[0]
                c.executemany('INSERT OR REPLACE INTO gaia_metadata VALUES(?,?)',[(k,str(v)) for k,v in dict(signature=signature,stores=processed,frames=frames,tiles=tiles).items()]);c.commit()
            self.force=False;self.status.update(ready=True,running=False,stores=processed,frames=frames,tiles=tiles,seconds=round(time.monotonic()-start,2))
            self.crops.ensure()
            log.info('Gaia index ready %s',self.status)
        except Exception as exc:
            log.exception('Gaia index failed');self.status.update(ready=False,running=False,error=str(exc))

    def frame_stars(self,frame):
        if frame.get('gaia_crop'):return self.stars(frame)
        if self.status['ready']:
            with self.index.connect() as c:
                row=c.execute('SELECT stars FROM gaia_frames WHERE store=? AND i=? AND bi=?',(frame['store'],frame['i'],frame['bi'])).fetchone()
            if row:return json.loads(row[0])
        return self.stars(frame)
