"""Per-source official HSC spans/heavy pixels and COSMOS instance masks.

HSC variable-length image arrays are read from the FITS heap for one source,
never by decoding the full heavy-footprint column. No detection is rerun.
"""
from __future__ import annotations
import io
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from threading import RLock,BoundedSemaphore
import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import Ellipse
from astropy.visualization import ZScaleInterval
from rendering import source_rows_from_zarr,Reader
from data import raw_crop,wcs_and_origin,frame_reader
from photometry import source_photometry,photometry_title,cosmos_catalog_entry

LOCK=RLock();SLOTS=BoundedSemaphore(2)

def lookup(a,ids,group):
    pick=np.flatnonzero(np.asarray(a['cat.archive'])==group);keys=np.asarray(a['id'])[pick];order=np.argsort(keys);keys=keys[order];pick=pick[order]
    out=[]
    for sid in ids:
        k=int(np.searchsorted(keys,sid))
        out.append(None if k==len(keys) or keys[k]!=sid else (int(a['row0'][pick[k]]),int(a['nrows'][pick[k]])))
    return out

def spans_at(h,row):
    fid=int(h[1].data['footprint'][row]);one=lookup(h[2].data,[fid],1)[0]
    if one is None:return np.empty((0,3),np.int32),None
    spanid=int(h[3].data['id'][one[0]]);span=lookup(h[2].data,[spanid],2)[0]
    if span is None:return np.empty((0,3),np.int32),None
    st,n=span;t=h[4].data[st:st+n]
    s=np.column_stack([t['y'],t['x0'],t['x1']]).astype(np.int32)
    heavy=lookup(h[2].data,[fid],4)[0]
    values=None
    if heavy is not None:
        # np.asarray preserves the heap descriptors rather than materializing all rows.
        descriptor=np.asarray(h[6].data)['image'][heavy[0]];count,offset=map(int,descriptor)
        base=h[6]._data_offset+int(h[6].header.get('THEAP',h[6].header['NAXIS1']*h[6].header['NAXIS2']))
        with open(h.filename(),'rb') as f:f.seek(base+offset);values=np.frombuffer(f.read(count*4),dtype='>f4').astype(np.float32)
        if len(values)!=sum(int(b-a+1) for _,a,b in s):raise ValueError('Heavy pixel count differs from SpanSet')
    return s,values

def bounds(spans,pad=12):
    if len(spans)==0:return [0,0,64,64]
    return [int(spans[:,1].min())-pad,int(spans[:,0].min())-pad,int(spans[:,2].max())+1+pad,int(spans[:,0].max())+1+pad]

def plane(spans,box,values=None):
    x0,y0,x1,y1=box;out=np.zeros((y1-y0,x1-x0),np.float32 if values is not None else bool);cursor=0
    for y,a,b in spans:
        n=int(b-a+1);xa,xb=max(int(a),x0),min(int(b)+1,x1)
        if y0<=y<y1 and xa<xb:
            out[y-y0,xa-x0:xb-x0]=True if values is None else values[cursor+xa-a:cursor+xb-a]
        cursor+=n
    return out

def source_shape(reader,frame,sid):
    return next((dict(s) for s in source_rows_from_zarr(reader,frame['i'],frame['bi']) if int(s['source_id'])==sid),None)

def include_kron(box,kron,limit=None):
    if kron is None:return box
    a,b,t=kron['major'],kron['minor'],kron['theta']
    dx=np.hypot(a*np.cos(t),b*np.sin(t));dy=np.hypot(a*np.sin(t),b*np.cos(t))
    result=[min(box[0],int(np.floor(kron['x']-dx))-8),min(box[1],int(np.floor(kron['y']-dy))-8),max(box[2],int(np.ceil(kron['x']+dx))+9),max(box[3],int(np.ceil(kron['y']+dy))+9)]
    if limit:result=[max(0,result[0]),max(0,result[1]),min(limit[0],result[2]),min(limit[1],result[3])]
    return result

def hsc_payload(frame,reader,sid):
    ref=Path(reader.attrs['reference_fits']);cat=ref.with_name(ref.name.replace('calexp-','meas-'))
    with fits.open(cat,memmap=True) as h:
        t=h[1].data;match=np.flatnonzero(np.asarray(t['id'])==sid)
        if not len(match):return {'available':False,'message':'官方 meas 中找不到该 ID（可能是新增中心）。'}
        row=int(match[0]);pid=int(t['parent'][row]);parent=row
        if pid:
            found=np.flatnonzero(np.asarray(t['id'])==pid)
            if len(found):parent=int(found[0])
        s,heavy=spans_at(h,row);ps,_=spans_at(h,parent)
        packed=np.asarray(t['flags'][row],bool);fm={str(h[1].header[k]):int(k[5:])-1 for k in h[1].header if k.startswith('TFLAG')}
        flags={k:bool(packed[v]) for k,v in fm.items() if k.startswith('deblend_')}
    kron=source_shape(reader,frame,sid)
    if kron:kron['x']+=frame['x'];kron['y']+=frame['y']
    childbox=include_kron(bounds(s),kron);parentbox=include_kron(bounds(ps),kron)
    # FITS is read in original tract coordinates, consistent with official spans.
    def science(box):
        f=dict(frame,x=box[0],y=box[1],w=box[2]-box[0],h=box[3]-box[1])
        a=dict(reader.attrs,image_fits=str(ref));return raw_crop(f,a)[0]
    childmask=plane(s,childbox);parentmask=plane(ps,parentbox)
    hp=None if heavy is None else plane(s,childbox,heavy)
    panels=[{'view':'child','title':'Official child footprint + Zarr Kron'},
            {'view':'child_mask','title':'Official SpanSet mask + Zarr Kron'},
            {'view':'heavy','title':'Official heavy-footprint allocated pixels + Zarr Kron' if hp is not None else 'No official HeavyFootprint for this record + Zarr Kron'},
            {'view':'parent','title':'Official parent region + child + Zarr Kron'}]
    return {'available':True,'panels':panels,'note':f'ID {sid}；parent {pid or sid}。底图为官方完整 coadd，与官方像素分配产品对应。彩色区域是官方 SpanSet，heavy 图保留分配像素中的零和负值。绿色椭圆为当前 Zarr adopted Kron。'+('此源没有存储 Zarr Kron。' if kron is None else '')+' Flags: '+json.dumps(flags),
            'childbox':childbox,'parentbox':parentbox,'childscience':science(childbox),'parentscience':science(parentbox),
            'childmask':childmask,'parentmask':parentmask,'child_in_parent':plane(s,parentbox),'heavy':hp,'kron':kron}

def cosmos_segment_source(path,sid):
    entry=cosmos_catalog_entry(path,sid)
    if entry is None:raise KeyError('COSMOS master catalog 中无该 ID')
    return entry['tile'],entry['segment']

def cosmos_payload(frame,reader,sid):
    a=reader.attrs;path=Path(a['source_catalog']);tile,segment=cosmos_segment_source(str(path),sid)
    segpath=path.parent/'segmentation_maps'/f'detection_chi2pos_SWLW_{tile}_segmap_v1.3.fits'
    w,origin=wcs_and_origin(frame,a);yy,xx=np.mgrid[:frame['h'],:frame['w']]
    ra,dec=w.pixel_to_world_values(xx+origin[0],yy+origin[1])
    with fits.open(segpath,memmap=True,do_not_scale_image_data=True) as hd:
        sh=next(h for h in hd if h.header.get('NAXIS')==2);sw=WCS(sh.header).celestial
        px,py=sw.world_to_pixel_values(ra,dec);xi=np.rint(px).astype(int);yi=np.rint(py).astype(int)
        good=(xi>=0)&(yi>=0)&(xi<sh.shape[1])&(yi<sh.shape[0]);raw=np.zeros(xx.shape,bool)
        v=sh.data[yi[good],xi[good]].astype(np.int64)*int(sh.header.get('BSCALE',1))+int(sh.header.get('BZERO',0));raw[good]=v==segment
    processed=np.zeros_like(raw);note='';parent=None
    if reader.has_array('band_segmentation_ids'):
        ids=reader.read_first_axis('band_segmentation_ids',frame['i'])[frame['bi']]
        wt=reader.read_first_axis('band_segmentation_weight',frame['i'])[frame['bi']]
        processed=(ids==sid)&(wt>0)
        if reader.has_array('segmentation_overlap_meta'):
            meta=reader.read_full_small('segmentation_overlap_meta')
            match=np.flatnonzero((meta[:,0]==frame['i'])&(meta[:,1]==frame['bi'])&(meta[:,2]==sid))
            if len(match):
                j=int(match[0]);_,_,_,parent,x,y,h,w=map(int,meta[j]);off=reader.read_full_small('segmentation_overlap_offsets');data=reader.read_full_small('segmentation_overlap_data')
                mask=np.unpackbits(data[int(off[j]):int(off[j+1])],bitorder='little',count=h*w).reshape(h,w).astype(bool)
                processed[:]=False;xa,ya,xb,yb=max(0,x),max(0,y),min(frame['w'],x+w),min(frame['h'],y+h)
                if xa<xb and ya<yb:processed[ya:yb,xa:xb]=mask[ya-y:yb-y,xa-x:xb-x]
                note='使用独立 overlap mask，未用 winner IDs 替代。'
        if reader.has_array('band_valid_mask'):processed &= reader.read_first_axis('band_valid_mask',frame['i'])[frame['bi']].astype(bool)
    else:note='当前 Zarr 没有实例 mask 数组。'
    science,_,_,_=raw_crop(frame,a);kron=source_shape(reader,frame,sid)
    y,x=np.nonzero(raw|processed)
    if len(x):box=[max(0,int(x.min())-20),max(0,int(y.min())-20),min(frame['w'],int(x.max())+21),min(frame['h'],int(y.max())+21)]
    elif kron:
        rad=max(64,math.ceil(max(kron['major'],kron['minor']))+20);cx,cy=kron['x'],kron['y'];box=[max(0,int(cx)-rad),max(0,int(cy)-rad),min(frame['w'],int(cx)+rad),min(frame['h'],int(cy)+rad)]
    else:box=[0,0,frame['w'],frame['h']]
    box=include_kron(box,kron,(frame['w'],frame['h']));x0,y0,x1,y1=box
    return {'available':True,'panels':[{'view':'original','title':'Original SExtractor mask + Zarr Kron'},{'view':'processed','title':'Stored Zarr training mask + Zarr Kron'}],
        'note':f'Source {sid}；原始 segmentation tile {tile} / segment {segment}，通过 WCS 最近邻投到本小块。处理后图使用已保存 mask 和有效像素；不重新生成标签。{note}'+('当前小块中无该源的有效训练 mask。' if not processed.any() else '')+('当前 Zarr 无该源 Kron。' if kron is None else ''),
        'box':box,'science':science[y0:y1,x0:x1],'original':raw[y0:y1,x0:x1],'processed':processed[y0:y1,x0:x1],'kron':kron}

def stored_payload(frame,reader,sid,include_science=True):
    """Gaia mode: inspect only stored masks, including independently packed overlaps."""
    if not reader.has_array('band_segmentation_ids'):
        return {'available':False,'message':'此 Zarr 未保存实例 mask。'}
    if frame.get('gaia_crop'):
        mask=reader.instance_mask(sid)
        if not mask.any():return {'available':False,'message':'此特写范围内没有此源已保存的有效 GT mask。'}
        return dict(available=True,panels=[dict(view='processed',title='Stored Zarr mask · Gaia centered')],
                    note='以 Gaia 为中心，仅读取已有 Zarr 实例 mask，未保存区域保持空缺。',
                    box=[0,0,512,512],science=raw_crop(frame,reader.attrs)[0],processed=mask,kron=source_shape(reader,frame,sid))
    ids=reader.read_first_axis('band_segmentation_ids',frame['i'])[frame['bi']]
    weight=reader.read_first_axis('band_segmentation_weight',frame['i'])[frame['bi']]
    mask=(ids==sid)&(weight>0)
    if reader.has_array('segmentation_overlap_meta'):
        meta=reader.read_full_small('segmentation_overlap_meta')
        match=np.flatnonzero((meta[:,0]==frame['i'])&(meta[:,1]==frame['bi'])&(meta[:,2]==sid))
        if len(match):
            j=int(match[0]);_,_,_,_,x,y,h,w=map(int,meta[j]);off=reader.read_full_small('segmentation_overlap_offsets');packed=reader.read_full_small('segmentation_overlap_data')
            instance=np.unpackbits(packed[int(off[j]):int(off[j+1])],bitorder='little',count=h*w).reshape(h,w).astype(bool)
            mask[:]=False;xa,ya,xb,yb=max(0,x),max(0,y),min(frame['w'],x+w),min(frame['h'],y+h)
            if xa<xb and ya<yb:mask[ya:yb,xa:xb]=instance[ya-y:yb-y,xa-x:xb-x]
    if reader.has_array('band_valid_mask'):mask&=reader.read_first_axis('band_valid_mask',frame['i'])[frame['bi']].astype(bool)
    if not mask.any():return {'available':False,'message':'当前小块没有此源已保存的有效 GT mask。'}
    science=raw_crop(frame,reader.attrs)[0] if include_science else None
    return dict(available=True,panels=[dict(view='processed',title='Stored Zarr training mask + Zarr Kron')],
                note='Gaia 查看：实例 mask、重叠实例和 Kron 仅读取 Zarr，不读取原始 segmentation 或重新生成标签。',
                box=[0,0,frame['w'],frame['h']],science=science,processed=mask,kron=source_shape(reader,frame,sid))

class Masks:
    def __init__(self,index):self.index=index;self._key=None;self._payload=None
    def payload(self,token,sid,stored_only=False):
        stored_only=stored_only or token.startswith('gaia:')
        if not re.fullmatch(r'-?\d+',str(sid)):raise ValueError('Source ID 必须是整数')
        sid=int(sid);key=(token,sid,stored_only)
        with LOCK:
            if self._key==key:return self._payload
            frame=self.index.frame(token);reader=frame_reader(self.index,frame)
            photometry=source_photometry(frame,reader.attrs,sid)
            if stored_only:result=stored_payload(frame,reader,sid)
            elif frame['category']=='cosmos' and not photometry['catalog_match']:result={'available':False,'message':'COSMOS 原始星表中无该 ID，mask不可用。'}
            elif frame['category']=='abell':result={'available':False,'message':'mask不可用','note':'Abell 未提供本浏览器使用的逐源 mask 产品。'}
            elif frame['category']=='cosmos':result=cosmos_payload(frame,reader,sid)
            else:result=hsc_payload(frame,reader,sid)
            result.update(band=frame['band'],region=frame['region'],photometry=photometry)
            result['note']=(result.get('note','')+' '+photometry['note']).strip()
            self._key=key;self._payload=result;return result
    def metadata(self,token,sid,stored_only=False):
        d=self.payload(token,sid,stored_only);return {k:d[k] for k in ('available','message','note','panels','band','region','photometry') if k in d}
    def image(self,token,sid,view,stored_only=False):
        with SLOTS,LOCK:
            p=self.payload(token,sid,stored_only)
            if not p['available']:raise ValueError(p.get('message','mask不可用'))
            if 'childbox' in p:
                parent=view=='parent';box=p['parentbox'] if parent else p['childbox'];science=p['parentscience'] if parent else p['childscience']
                mask=p['parentmask'] if parent else p['childmask'];data=p.get('heavy') if view=='heavy' else science
            else:box=p['box'];science=p['science'];mask=p[view];data=science
            fig=Figure(figsize=(6,6),dpi=110);canvas=FigureCanvasAgg(fig);ax=fig.add_subplot(111)
            extent=[box[0]-.5,box[2]-.5,box[1]-.5,box[3]-.5]
            absent=data is None
            if absent:data=np.zeros_like(science)
            elif view=='heavy':data=np.where(mask,data,np.nan)
            valid=data[np.isfinite(data)]
            try:lo,hi=ZScaleInterval().get_limits(valid)
            except Exception:lo,hi=0,1
            if hi<=lo:hi=lo+1
            step=max(1,math.ceil(max(data.shape)/1000))
            ax.imshow(data[::step,::step],origin='lower',extent=extent,cmap='gray',vmin=lo,vmax=hi,interpolation='nearest')
            if absent:ax.text(.5,.90,'No official HeavyFootprint stored\n(not a zero-flux measurement)',transform=ax.transAxes,ha='center',va='top',color='white',fontsize=9,bbox=dict(facecolor='black',alpha=.7))
            if view=='child_mask':
                ax.imshow(mask,origin='lower',extent=extent,cmap='gray_r',vmin=0,vmax=1,interpolation='nearest')
            elif view!='heavy':
                rgba=np.zeros((*mask.shape,4));rgba[mask]=[1,.5,.05,.32];ax.imshow(rgba[::step,::step],origin='lower',extent=extent,interpolation='nearest')
            if mask.any():ax.contour(np.arange(box[0],box[2])[::step],np.arange(box[1],box[3])[::step],mask[::step,::step],levels=[.5],colors=['#ff9933'],linewidths=.65)
            if view=='parent' and p['child_in_parent'].any():ax.contour(np.arange(box[0],box[2])[::step],np.arange(box[1],box[3])[::step],p['child_in_parent'][::step,::step],levels=[.5],colors=['#00ddff'],linewidths=.8)
            k=p.get('kron')
            if k:
                ax.add_patch(Ellipse((k['x'],k['y']),2*abs(k['major']),2*abs(k['minor']),angle=np.degrees(k['theta']),fill=False,edgecolor='#00ff66',linewidth=1.1))
                ax.plot(k['x'],k['y'],'+',color='#00ff66',ms=5)
            ax.set_xlim(box[0]-.5,box[2]-.5);ax.set_ylim(box[1]-.5,box[3]-.5);ax.tick_params(labelsize=8)
            ax.set_xlabel('Original tract pixel X (0-based)' if 'childbox' in p else 'Tile pixel X (0-based)',fontsize=8)
            ax.set_ylabel('Y (0-based)',fontsize=8);ax.set_title(f'{p["band"]} | Source {sid} | {view}\n{photometry_title(p["photometry"])}\ngreen: stored Zarr Kron',fontsize=9)
            fig.tight_layout(pad=.6);buf=io.BytesIO();canvas.print_png(buf);fig.clear();return buf.getvalue()
