"""Reuse CELLECT scaling/label semantics; render lower-origin tiles and layers."""
from __future__ import annotations
import io
import json
import logging
import math
import sys
import time
from collections import OrderedDict
from threading import Lock, BoundedSemaphore
import numpy as np
from PIL import Image,ImageDraw
from matplotlib import colormaps
import os
from pathlib import Path
sys.path.insert(0,str(Path(os.environ.get('CELLECT_ROOT',str(Path(__file__).resolve().parents[3])))))
from eval.hsctiles.browser_core import _display_scaled_plane
from eval.eval_utils import (input_channel_to_rgb,input_channel_display_limits,
    source_rows_from_zarr,strict_centers_from_zarr,centers_from_zarr,PU_COLORS,CONF_COLORS,
    label_mask_overlay,zscale_rgb)
from data import Reader,raw_crop,wcs_and_origin,ignore_centers,grid_index,frame_reader

log=logging.getLogger('zarr-browser')
LABELS={0:'none',1:'clean',2:'weak_shape',3:'ordinary_ignore',4:'background',5:'strict_center_only',6:'restricted_bright_region',7:'strict_ignore',8:'star_wings'}
SHAPE_COLORS={1:'#00a040',2:'#00d8ef',4:'#b040df',5:'#b040df'}

def png(a):
    a=np.asarray(a)
    a=np.uint8(np.clip(np.nan_to_num(a),0,1)*255+.5)
    im=Image.fromarray(np.flipud(a));b=io.BytesIO();im.save(b,format='PNG');return b.getvalue()

def number(q,k,default):
    try:v=float(q.get(k,default));return v if math.isfinite(v) else default
    except (TypeError,ValueError):return default

class Renderer:
    def __init__(self,index,workers=6,cache_mb=128):
        self.index=index;self.slots=BoundedSemaphore(workers);self.cache=OrderedDict();self.cache_lock=Lock();self.cache_bytes=0;self.limit=cache_mb*1024**2
    def remember(self,key,value):
        if len(value)>self.limit:return value
        with self.cache_lock:
            if key in self.cache:self.cache_bytes-=len(self.cache.pop(key))
            self.cache[key]=value;self.cache_bytes+=len(value)
            while self.cache_bytes>self.limit:self.cache_bytes-=len(self.cache.popitem(last=False)[1])
        return value
    def render(self,token,q):
        key=(token,json.dumps(q,sort_keys=True))
        with self.cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key);return self.cache[key]
        start=time.monotonic()
        with self.slots:
            f=self.index.frame(token);r=frame_reader(self.index,f);bi=f['bi'];i=f['i'];a=r.attrs
            layer=q.get('layer','base')
            if layer=='ignore':
                v=r.read_first_axis('band_pu_class_mask',i)[bi];rgba=np.zeros((*v.shape,4),np.float32)
                selected=np.isin(v,[3,7]);rgba[selected]=[1,.12,.12,np.clip(number(q,'alpha',.35),0,1)]
                result=png(rgba)
            elif layer=='dense':
                v=r.read_first_axis('band_pu_class_mask',i)[bi];rgba=np.zeros((*v.shape,4),np.float32)
                for k,color in PU_COLORS.items():rgba[v==k,:3]=color;rgba[v==k,3]=np.clip(number(q,'alpha',.20),0,1)
                result=png(rgba)
            elif layer=='confidence':
                v=r.read_first_axis('band_confidence',i)[bi];rgba=np.zeros((*v.shape,4),np.float32)
                for k,color in CONF_COLORS.items():rgba[v==k,:3]=color;rgba[v==k,3]=np.clip(number(q,'alpha',.72),0,1)
                result=png(rgba)
            elif q.get('view')=='dense_overlay':
                # Same compositing function as visualize_labels.py. Class IDs
                # select categorical colours; they are never intensity values.
                if q.get('source','fits')=='fits':
                    image,_,_,_=raw_crop(f,a);background=zscale_rgb(image)
                else:
                    stack=r.read_first_axis('images',i)[bi]
                    if stack.ndim==2:stack=stack[None]
                    channel=min(1,len(stack)-1);image=stack[channel]
                    background=input_channel_to_rgb(image,scaling=a.get('image_scaling_mode','zscore'),channel_index=channel,
                        clip_threshold=float(a.get('image_clip_threshold',a.get('clip_threshold',3))))
                if q.get('invert')=='1':background=1-background
                classes=r.read_first_axis('band_pu_class_mask',i)[bi]
                rgb=label_mask_overlay(image,classes,alpha=np.clip(number(q,'alpha',.20),0,1),background_rgb=background)
                result=png(rgb)
            else:
                source=q.get('source','fits');view=q.get('view','gray');channel=int(q.get('channel',1));channel=max(0,min(channel,2))
                if source=='fits':
                    image,_,_,_=raw_crop(f,a)
                    if view.startswith('heat'):
                        scaled=self.scale(image,q);rgb=colormaps.get_cmap(q.get('cmap','magma'))(scaled)[...,:3]
                    else:
                        scaled=self.scale(image,q);rgb=np.repeat(scaled[...,None],3,axis=-1)
                else:
                    image=r.read_first_axis('images',i)[bi]
                    if image.ndim==2:image=image[None]
                    mode=a.get('image_scaling_mode','zscore');threshold=float(a.get('clip_threshold',a.get('image_clip_threshold',3)))
                    if view=='rgb':
                        channels=[input_channel_to_rgb(c,scaling=mode,channel_index=k,clip_threshold=threshold)[...,0] for k,c in enumerate(image)]
                        rgb=np.stack([channels[min(k,len(channels)-1)] for k in range(3)],axis=-1)
                    else:
                        channel=min(channel,len(image)-1)
                        rgb=input_channel_to_rgb(image[channel],scaling=mode,channel_index=channel,clip_threshold=threshold)
                        if view=='heat':rgb=colormaps.get_cmap(q.get('cmap','magma'))(rgb[...,0])[...,:3]
                if q.get('view') in ('confidence_heat','dense_heat','shape_weight_heat'):
                    name={'confidence_heat':'band_confidence','dense_heat':'band_pu_class_mask','shape_weight_heat':'band_shape_weight'}[q['view']]
                    v=r.read_first_axis(name,i)[bi].astype(float)
                    while v.ndim>2:v=np.max(v,axis=0)
                    vmax=4 if name=='band_confidence' else 8 if name=='band_pu_class_mask' else max(1,float(v.max()))
                    rgb=colormaps.get_cmap(q.get('cmap','magma'))(v/vmax)[...,:3]
                if q.get('invert')=='1':rgb=1-rgb
                result=png(rgb)
        log.info('render %s layer=%s source=%s view=%s seconds=%.3f',token,layer,q.get('source','fits'),q.get('view','gray'),time.monotonic()-start)
        return self.remember(key,result)
    def scale(self,image,q):
        mode=q.get('scale','zscale')
        if mode=='zscore':
            from data_filtering.sam_input_scaling import current_sam_zscore
            v,_=current_sam_zscore(image);clip=max(.1,number(q,'clip',5));return np.clip((v+clip)/(2*clip),0,1)
        return _display_scaled_plane(image,display_scaling=mode,
            scale_custom=q.get('custom')=='1',scale_low_pct=number(q,'low_pct',0),scale_high_pct=number(q,'high_pct',100),
            scale_low_value=None if not q.get('low') else number(q,'low',0),scale_high_value=None if not q.get('high') else number(q,'high',1),
            log_a=number(q,'log_a',1000),lupton_stretch=number(q,'stretch',.5),lupton_q=number(q,'q',20),anscombe_scale=number(q,'anscombe',1000))
    def metadata(self,token,include_ignore=False,zarr_only=False):
        f=self.index.frame(token);r=frame_reader(self.index,f);a=r.attrs;i=f['i'];bi=f['bi']
        zarr_only=zarr_only or bool(f.get('gaia_crop'))
        shapes=source_rows_from_zarr(r,i,bi);strict=strict_centers_from_zarr(r,i,bi);centers=centers_from_zarr(r,i,bi)
        for row in shapes+strict+centers:row['source_id']=str(row['source_id'])
        pu=r.read_first_axis('band_pu_class_mask',i)[bi];conf=r.read_first_axis('band_confidence',i)[bi]
        dense_counts={LABELS[int(k)]:int(v) for k,v in zip(*np.unique(pu,return_counts=True))}
        result={'frame':f,'shapes':shapes,'strict':strict,'centers':centers,'dense_counts':dense_counts,
                'confidence_counts':{str(int(k)):int(v) for k,v in zip(*np.unique(conf,return_counts=True))},
                'scaling':a.get('image_scaling_mode'),'image_fits':a.get('image_fits'),'reference_fits':a.get('reference_fits'),
                'input_clip_threshold':float(a.get('image_clip_threshold',a.get('clip_threshold',3))),
                'parent_bounds':a.get('parent_bounds'),'segmentation_supervision':a.get('segmentation_supervision'),
                'coordinate_note':'Zarr tile_x0/y0; HSC 为 tract 像素，COSMOS 为整 pointing 像素，Abell 为 parent 内像素（已包含 packed shift）。',
                'ignore':[],'ignore_note':'ignore 默认关闭；开启后按原星表中心与已保存 dense ignore 核对，不重新计算 SNR。'}
        result['raw_fits_note']='Abell 跨 parent 的大源小块：parent 内保持原像素，跨界部分从完整半数 coadd 按训练 WCS 做有限值归一的双线性采样。' if f['category']=='abell' and (f['x']<0 or f['y']<0 or f['x']+f['w']>4096 or f['y']+f['h']>4096) else '按 Zarr 保存的坐标截取 image_fits。'
        if zarr_only:
            result['ignore_note']='Gaia 查看仅读取已保存 Zarr 标签；ignore 显示 dense 类别 3/7 的红色区域。Zarr 未保存的 ignore 源 ID/中心不从原星表补造。'
        if f.get('gaia_crop'):
            result['label_coverage']=r.provenance();result['target']=f['target']
            result['ignore_note']+=f" 以 Gaia 对象居中，保留原像素（中心误差≤0.5像素）。已有标签覆盖 {100*result['label_coverage']['covered_pixels']/512**2:.1f}%；未覆盖区域不当作背景。"
        if include_ignore and not zarr_only:
            try:result['ignore'],result['ignore_note']=ignore_centers(f,a,pu,{v['source_id'] for v in centers+strict+shapes})
            except Exception as exc:result['ignore_note']='Ignore 星表读取失败：'+str(exc);log.exception('ignore %s',token)
        try:
            w,origin=wcs_and_origin(f,a);ra,dec=w.pixel_to_world_values(origin[0]+f['w']/2,origin[1]+f['h']/2)
            result['sky_center']=[float(ra),float(dec)]
        except Exception as exc:result['wcs_note']=str(exc)
        if zarr_only and f['category'] in ('cosmos','abell') and hasattr(self.index,'gaia'):
            result['gaia']=self.index.gaia.frame_stars(f);result['grid_index']=grid_index(f)
        return result
    def pixel(self,token,x,y):
        f=self.index.frame(token);r=Reader(f['path']);w,origin=wcs_and_origin(f,r.attrs)
        ra,dec=w.pixel_to_world_values(origin[0]+x,origin[1]+y)
        return {'x':x,'y':y,'full_x':f['x']+x,'full_y':f['y']+y,'ra':float(ra),'dec':float(dec)}
    def reg(self,token):
        meta=self.metadata(token);f=meta['frame'];lines=['# Region file format: DS9 version 4.1','image']
        for s in meta['shapes']:
            color={1:'green',2:'cyan',4:'magenta',5:'magenta'}.get(s['class_id'],'yellow')
            lines.append(f'ellipse({s["x"]+1:.4f},{s["y"]+1:.4f},{s["major"]:.4f},{s["minor"]:.4f},{np.degrees(s["theta"]):.4f}) # color={color} text={{{s["source_id"]}}}')
        for s in meta['strict']:lines.append(f'point({s["x"]+1:.4f},{s["y"]+1:.4f}) # point=cross color=magenta text={{{s["source_id"]}}}')
        return ('\n'.join(lines)+'\n').encode()
