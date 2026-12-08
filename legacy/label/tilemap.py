"""Spatial browsing of the actual stored Zarr grid and centered stamps."""
from __future__ import annotations
import json
import re
from collections import defaultdict
from data import attrs,fits_info,grid_index
from preprocessing.utils.inputs import edge_aligned_starts

class TileMap:
    def __init__(self,index):self.index=index
    def build(self,q):
        gaia=q.get('gaia')=='1'
        if gaia:return self.index.gaia.crops.tilemap(q)
        if gaia:q=dict(q,proposal='*',region='*',variant='*',pointing='*' if q.get('category')=='abell' else q.get('pointing','*'))
        category=q.get('category','hsc_half');where=['s.category=?'];args=[category]
        for k in ('proposal','pointing','region','variant'):
            if q.get(k,'') not in ('','*'):where.append('s.'+k+'=?');args.append(q[k])
        if category.startswith('hsc') and q.get('region','*')=='*':raise ValueError('HSC 索引图请先选择具体 patch。')
        if q.get('pointing','*')=='*' and not (gaia and category=='abell'):raise ValueError('请先选择具体 pointing / tract。')
        if category=='cosmos' and q.get('proposal','*')=='*' and not gaia:raise ValueError('COSMOS 索引图请先选择具体 proposal。')
        with self.index.connect() as c:
            stores=[dict(r) for r in c.execute('SELECT s.* FROM stores s WHERE '+' AND '.join(where),args)]
            if not stores:raise ValueError('此范围没有 Zarr store')
            extra=" AND p.w=512 AND p.h=512 AND p.tile IN (SELECT tile FROM gaia_frames)" if gaia else ''
            rows=[dict(r) for r in c.execute('''SELECT p.tile,p.x,p.y,p.w,p.h,p.kind,MIN(p.name) name,MIN(s.path) path,
                s.category,s.proposal,s.pointing,s.region,s.variant,GROUP_CONCAT(DISTINCT p.band) bands,COUNT(*) sample_count
                FROM samples p JOIN stores s ON p.store=s.id WHERE '''+' AND '.join(where)+
                extra+' GROUP BY p.tile,s.category,s.proposal,s.pointing,s.region,s.variant ORDER BY s.region,s.variant,p.kind,p.y,p.x',args)]
        parents={};allbands=set();cells={};sequences={}
        for store in stores:
            allbands.update(json.loads(store['bands']))
            reg=store['region']
            if reg in parents:continue
            a=attrs(store['path']);size=int(a.get('tile_size',512));stride=int(a.get('stride',size))
            if category.startswith('hsc'):
                _,head,shape=fits_info(a['image_fits']);ox=int(round(-float(head.get('LTV1',0))));oy=int(round(-float(head.get('LTV2',0))))
                box=[0,0,shape[1],shape[0]];stored_origin=[ox,oy];shift=[-ox,-oy]
            elif category=='cosmos':
                box=list(map(int,a['parent_bounds']));stored_origin=box[:2];shift=[0,0]
            else:
                box=list(map(int,a['parent_bounds']));stored_origin=[0,0];shift=box[:2]
            parents[reg]={'region':reg,'bounds':box,'stored_origin':stored_origin,'shift':shift,'stride':stride,'tile_size':size}
            xs=edge_aligned_starts(box[2]-box[0],size,stride);ys=edge_aligned_starts(box[3]-box[1],size,stride)
            sequences[reg]=(xs,ys)
            # Missing cells indicate no retained Zarr sample, not a known
            # physical lack of coverage or a specific rejection reason.
            for row,y in enumerate(ys):
                for col,x in enumerate(xs):
                    gx,gy=box[0]+x,box[1]+y;key=('grid',gx,gy,size,size)
                    gridrow,gridcol=(gy//size,gx//size) if category=='cosmos' else (row,col)
                    cell=cells.setdefault(key,dict(x=gx,y=gy,w=size,h=size,kind='grid',row=gridrow,col=gridcol,regions=[],members=[],marker_size=min(stride,size)))
                    if reg not in cell['regions']:cell['regions'].append(reg)
        for member in rows:
            p=parents[member['region']];gx=member['x']+p['shift'][0];gy=member['y']+p['shift'][1]
            key=(member['kind'],gx,gy,member['w'],member['h']);xs,ys=sequences[member['region']]
            localx=gx-p['bounds'][0];localy=gy-p['bounds'][1]
            row=ys.index(localy) if localy in ys else None;col=xs.index(localx) if localx in xs else None
            match=re.search(r'grid_r(\d+)_c(\d+)',member['name'])
            if match:row,col=map(int,match.groups())
            if category=='cosmos' and member['kind']=='grid':row,col=gy//member['h'],gx//member['w']
            if gaia and member['kind']!='grid':
                gi=grid_index(member);row,col=gi['row'],gi['col']
            cell=cells.setdefault(key,dict(x=gx,y=gy,w=member['w'],h=member['h'],kind=member['kind'],row=row,col=col,regions=[],members=[],marker_size=min(p['stride'],member['w'])))
            if member['region'] not in cell['regions']:cell['regions'].append(member['region'])
            member['bands']=member['bands'].split(',');member['row']=row;member['col']=col
            cell['members'].append(member)
        ordered=sorted((c for c in cells.values() if not gaia or c['members']),key=lambda r:(r['kind'],r['y'],r['x']))
        for i,cell in enumerate(ordered):cell['id']=str(i)
        xx=[p['bounds'][0] for p in parents.values()]+[c['x'] for c in ordered]
        yy=[p['bounds'][1] for p in parents.values()]+[c['y'] for c in ordered]
        x1=[p['bounds'][2] for p in parents.values()]+[c['x']+c['w'] for c in ordered]
        y1=[p['bounds'][3] for p in parents.values()]+[c['y']+c['h'] for c in ordered]
        return {'scope':{k:q.get(k,'*') for k in ('category','proposal','pointing','region','variant')},
            'bands':sorted(allbands),'parents':list(parents.values()),'bounds':[min(xx),min(yy),max(x1),max(y1)],'cells':ordered,
            'coordinate_note':('Gaia RP≤18：COSMOS 按完整 pointing、Abell 按整场选块；大源居中特写的 r/c 使用中心所在网格。' if gaia else '')+'HSC 图中为 patch 局部像素；COSMOS 为完整 pointing 像素及全图 row/col（512 像素步长）；Abell 为共同整场网格像素。悬停同时给出 Zarr 保存坐标。',
            'missing_note':'仅显示已有 512×512 Zarr 样本中包含 RP≤18 Gaia 对象的位置；未重切图或生成标签。' if gaia else '灰格＝没有保留 Zarr grid 样本；不表示已确认没有观测，也不推断剔除原因。',
            'counts':{'spatial_cells':len(ordered),'retained_cells':sum(bool(c['members']) for c in ordered),'tile_records':len(rows)}}

    def locate(self,tile,size=4,gaia=False):
        if not re.fullmatch(r'[0-9a-f]{16}',tile):raise ValueError('Invalid tile ID')
        if gaia and hasattr(self.index,'gaia') and self.index.gaia.status.get('ready'):
            centered=self.index.gaia.crops.locate(tile)
            if centered is not None:return centered
        with self.index.connect() as c:
            row=c.execute('SELECT p.*,s.category,s.proposal,s.pointing,s.region,s.variant FROM samples p JOIN stores s ON s.id=p.store WHERE p.tile=? LIMIT 1',(tile,)).fetchone()
            if row is None:raise KeyError('Tile not found')
            r=dict(row)
            rank=c.execute('''SELECT COUNT(DISTINCT p.tile) FROM samples p JOIN stores s ON s.id=p.store
                WHERE s.category=? AND s.proposal=? AND s.pointing=? AND s.region=? AND s.variant=? AND p.kind=?
                AND (p.y<? OR (p.y=? AND p.x<?))''',[r[k] for k in ('category','proposal','pointing','region','variant','kind')]+[r['y'],r['y'],r['x']]).fetchone()[0]
        size=max(1,min(30,int(size)))
        return {'tile':tile,'query':{k:r[k] for k in ('category','proposal','pointing','region','variant','kind')},'page':rank//size,'ordinal':rank+1,'x':r['x'],'y':r['y']}
