'use strict';
var tileMap={data:null,bands:new Set(),selected:new Set(),visible:[],transform:null,drag:null,request:0};
function mapMessage(s,bad){$('mapStatus').textContent=s;$('mapStatus').classList.toggle('error',!!bad);}
function mapFilters(reset,fromMain){
 var rows=currentCategory().regions;
 ['Proposal','Pointing','Region','Variant'].forEach(function(label){
  var key=label.toLowerCase(),id='map'+label,values=unique(rows.map(function(r){return r[key];}));
  fillSelect(id,values,!reset);
  if(fromMain&&values.indexOf(value(key))>=0)$(id).value=value(key);
  var required=key==='pointing'&&(!gaiaMode()||state.category==='cosmos')||key==='region'&&state.category.indexOf('hsc')===0||key==='proposal'&&state.category==='cosmos'&&!gaiaMode();
  var hide=gaiaMode()&&(key!=='pointing'||state.category==='abell');$(id).closest('label').style.display=hide?'none':'';if(hide)$(id).value='*';
  if(required&&value(id)==='*'&&values.length)$(id).value=values[0];
  rows=rows.filter(function(r){return value(id)==='*'||r[key]===value(id);});
 });
}
async function loadTileMap(){
 var serial=++tileMap.request;tileMap.data=null;tileMap.selected.clear();$('mapMembers').replaceChildren();$('mapHover').textContent='点击查看；Shift + 点击多选；拖动框选；横轴 x 向右、纵轴 y 向上。';drawTileMap();mapMessage('读取实际小块位置与网格…');
 try{var q={category:state.category,gaia:gaiaMode()?'1':'0'};['proposal','pointing','region','variant'].forEach(function(k){q[k]=value('map'+k[0].toUpperCase()+k.slice(1));});var d=await api('/api/tilemap',q);if(serial!==tileMap.request)return;tileMap.data=d;
  tileMap.bands=new Set(d.bands.filter(function(b){return state.bands.has(b);}));if(!tileMap.bands.size)tileMap.bands=new Set(d.bands);
  $('mapBands').replaceChildren();d.bands.sort(bandOrder).forEach(function(b){var l=node('label'),c=document.createElement('input');c.type='checkbox';c.checked=tileMap.bands.has(b);c.onchange=function(){if(c.checked)tileMap.bands.add(b);else tileMap.bands.delete(b);tileMap.selected.clear();$('mapMembers').replaceChildren();drawTileMap();};l.append(c,document.createTextNode(b));$('mapBands').appendChild(l);});
  $('mapNotes').textContent=d.coordinate_note+' '+d.missing_note;drawTileMap();
 }catch(e){mapMessage(e.message,true);}
}
function mapCount(c){var b=new Set();c.members.forEach(function(m){m.bands.forEach(function(v){if(tileMap.bands.has(v))b.add(v);});});return b.size;}
function mapCandidates(){if(!tileMap.data)return[];return tileMap.data.cells.filter(function(c){if(value('mapKind')!=='all'&&c.kind!==value('mapKind'))return false;var n=mapCount(c);return n>=Number(value('mapMinBands'))&&(!checked('mapAllBands')||tileMap.bands.size>0&&n===tileMap.bands.size);});}
function selectedMembers(){var seen=new Map();if(tileMap.data)tileMap.data.cells.forEach(function(c){if(tileMap.selected.has(c.id))c.members.forEach(function(m){if(m.bands.some(function(b){return tileMap.bands.has(b);}))seen.set(m.tile,m);});});return Array.from(seen.values());}
function drawTileMap(){
 var canvas=$('tileMapCanvas'),ctx=canvas.getContext('2d'),W=canvas.width,H=canvas.height;ctx.fillStyle='#0b1420';ctx.fillRect(0,0,W,H);tileMap.visible=[];
 if(!tileMap.data){$('mapSelected').textContent='未选小块';return;}
 var d=tileMap.data,b=d.bounds,pad=60,s=Math.min((W-pad*2)/(b[2]-b[0]),(H-pad*2)/(b[3]-b[1])),left=(W-(b[2]-b[0])*s)/2,top=(H-(b[3]-b[1])*s)/2;
 var X=function(x){return left+(x-b[0])*s;},Y=function(y){return H-top-(y-b[1])*s;};tileMap.transform={s:s,X:X,Y:Y,bounds:b,left:left,top:top};
 var cells=mapCandidates(),max=Math.max(1,tileMap.bands.size);tileMap.visible=cells;
 cells.forEach(function(c){var n=mapCount(c),width=c.marker_size*s*.94,cx=X(c.x+c.w/2),cy=Y(c.y+c.h/2);ctx.fillStyle=n?'hsl('+(220-180*n/max)+',70%,'+(35+20*n/max)+'%)':'#3f4955';ctx.strokeStyle=tileMap.selected.has(c.id)?'#fff390':'#172536';ctx.lineWidth=tileMap.selected.has(c.id)?3:.6;
  ctx.beginPath();if(c.kind==='large_source'){ctx.moveTo(cx,cy-width/2);ctx.lineTo(cx+width/2,cy);ctx.lineTo(cx,cy+width/2);ctx.lineTo(cx-width/2,cy);ctx.closePath();}else ctx.rect(cx-width/2,cy-width/2,width,width);ctx.fill();ctx.stroke();
  if(width>23){ctx.font='12px sans-serif';ctx.fillStyle='#fff';ctx.textAlign='center';ctx.fillText(String(n),cx,cy+4);}
 });
 ctx.save();ctx.setLineDash([5,4]);ctx.strokeStyle='#b8d3ed99';ctx.lineWidth=1;d.parents.forEach(function(p){var v=p.bounds;ctx.strokeRect(X(v[0]),Y(v[3]),(v[2]-v[0])*s,(v[3]-v[1])*s);});ctx.restore();
 if(d.parents.length<30){ctx.font='10px sans-serif';ctx.textAlign='left';ctx.fillStyle='#c3dbf5';d.parents.forEach(function(p){ctx.fillText(p.region,X(p.bounds[0])+3,Y(p.bounds[3])+12);});}
 ctx.fillStyle='#c2d6eb';ctx.font='12px sans-serif';ctx.textAlign='center';for(var i=0;i<=4;i++){var x=b[0]+(b[2]-b[0])*i/4,y=b[1]+(b[3]-b[1])*i/4;ctx.fillText(String(Math.round(x)),X(x),H-top+20);ctx.textAlign='right';ctx.fillText(String(Math.round(y)),left-8,Y(y)+4);ctx.textAlign='center';}ctx.fillText('x / pixel',W/2,H-5);ctx.textAlign='left';ctx.fillText('y / pixel ↑',10,20);ctx.fillText('颜色 / 数字 = 所选波段可用数（0–'+tileMap.bands.size+'）；灰色 = 无保留样本',left,24);
 if(tileMap.drag&&tileMap.drag.moved){var a=tileMap.drag;ctx.fillStyle='#87caff22';ctx.strokeStyle='#87caff';ctx.fillRect(a.x,a.y,a.endX-a.x,a.endY-a.y);ctx.strokeRect(a.x,a.y,a.endX-a.x,a.endY-a.y);}
 var members=selectedMembers();$('mapSelected').textContent='选中 '+tileMap.selected.size+' 个图上位置 / '+members.length+' 个区域与分组记录';$('mapApply').disabled=!members.length;$('mapExport').disabled=!members.length;
 mapMessage(cells.length+' 个显示位置；'+cells.filter(function(c){return mapCount(c)>0;}).length+' 个有保留样本；共 '+d.counts.tile_records+' 个区域与分组记录。拖动框选，Shift + 点击增删选择。');
}
function mapPoint(e){var r=$('tileMapCanvas').getBoundingClientRect();return{x:(e.clientX-r.left)*1000/r.width,y:(e.clientY-r.top)*760/r.height};}
function hitCells(p){var t=tileMap.transform;if(!t)return[];return tileMap.visible.filter(function(c){return Math.abs(t.X(c.x+c.w/2)-p.x)<=c.marker_size*t.s/2&&Math.abs(t.Y(c.y+c.h/2)-p.y)<=c.marker_size*t.s/2;}).sort(function(a,b){return (a.w*a.h)-(b.w*b.h);});}
function describeCells(cells){$('mapMembers').replaceChildren();if(!cells.length){$('mapMembers').appendChild(node('p','muted','没有匹配的保留小块。'));return;}cells.forEach(function(c){var title=node('div','mapMember',(c.kind==='grid'?'r'+c.row+' c'+c.col:(gaiaMode()?'亮星特写 / Zarr 大源块 · r'+c.row+' c'+c.col:'大源居中'))+' · 图上 ('+c.x+', '+c.y+')');$('mapMembers').appendChild(title);if(!c.members.length)title.appendChild(node('p','muted','此网格没有保留 Zarr 样本。'));c.members.forEach(function(m){var row=node('div','mapMember'),btn=node('button',null,'打开');row.append(node('div',null,m.region+' · group '+(m.variant||'default')),node('div',null,'Zarr ('+m.x+', '+m.y+') · '+m.bands.join(', ')));btn.onclick=function(){jumpToMapTile(m.tile);};row.appendChild(btn);$('mapMembers').appendChild(row);});});}
async function jumpToMapTile(id){try{var r=await api('/api/locate',{tile:id,size:value('size'),gaia:gaiaMode()?'1':'0'});state.selection=gaiaMode()?[id]:[];state.focusTile=id;$('search').value='';['proposal','pointing','region','variant'].forEach(function(k){$(k).value=r.query[k];filters(false);});$('kind').value=r.query.kind;state.page=gaiaMode()?0:r.page;$('tileMapDialog').close();await loadPage();}catch(e){mapMessage(e.message,true);}}
function chooseCells(cells,add){if(!add)tileMap.selected.clear();cells.forEach(function(c){if(mapCount(c)>0)tileMap.selected.add(c.id);});drawTileMap();describeCells(cells);}
$('openTileMap').onclick=function(){mapFilters(true,true);if(gaiaMode())$('mapKind').value='all';$('tileMapDialog').showModal();loadTileMap();};
$('closeTileMap').onclick=function(){$('tileMapDialog').close();};$('reloadTileMap').onclick=loadTileMap;
['Proposal','Pointing','Region','Variant'].forEach(function(k){$('map'+k).onchange=function(){mapFilters(false,false);loadTileMap();};});
['mapKind','mapMinBands','mapAllBands'].forEach(function(k){$(k).onchange=function(){tileMap.selected.clear();$('mapMembers').replaceChildren();drawTileMap();};});
var mapCanvas=$('tileMapCanvas');
mapCanvas.onpointerdown=function(e){var p=mapPoint(e);tileMap.drag={x:p.x,y:p.y,endX:p.x,endY:p.y,moved:false,add:e.shiftKey};mapCanvas.setPointerCapture(e.pointerId);};
mapCanvas.onpointermove=function(e){var p=mapPoint(e),a=tileMap.drag;if(a){a.endX=p.x;a.endY=p.y;a.moved=a.moved||Math.hypot(p.x-a.x,p.y-a.y)>6;if(a.moved)drawTileMap();}var hits=hitCells(p);if(hits.length){var c=hits[0];$('mapHover').textContent=(c.kind==='grid'?'r'+c.row+' c'+c.col:c.kind)+' · 图上 ('+c.x+', '+c.y+') · '+mapCount(c)+' 个所选波段 · Zarr: '+c.members.map(function(m){return '('+m.x+', '+m.y+') '+m.region+' '+(m.variant||'default');}).join('; ');}else $('mapHover').textContent='点击查看；Shift + 点击多选；拖动框选。';};
mapCanvas.onpointerup=function(e){var a=tileMap.drag;if(!a)return;tileMap.drag=null;var p=mapPoint(e);if(a.moved){var t=tileMap.transform;chooseCells(tileMap.visible.filter(function(c){var x=t.X(c.x+c.w/2),y=t.Y(c.y+c.h/2);return x>=Math.min(a.x,p.x)&&x<=Math.max(a.x,p.x)&&y>=Math.min(a.y,p.y)&&y<=Math.max(a.y,p.y);}),a.add);}else{var hits=hitCells(p);if(a.add){hits.forEach(function(c){if(mapCount(c)>0){if(tileMap.selected.has(c.id))tileMap.selected.delete(c.id);else tileMap.selected.add(c.id);}});drawTileMap();describeCells(hits);}else chooseCells(hits,false);}};
mapCanvas.onpointercancel=function(){tileMap.drag=null;drawTileMap();};
$('mapFindPixel').onclick=function(){if(!tileMap.data)return;if(!value('mapX')||!value('mapY')){mapMessage('请输入 x 和 y。',true);return;}var x=Number(value('mapX')),y=Number(value('mapY'));chooseCells(tileMap.visible.filter(function(c){return c.x<=x&&c.x+c.w>x&&c.y<=y&&c.y+c.h>y&&mapCount(c)>0;}),false);};
$('mapFindRC').onclick=function(){if(!value('mapRow')||!value('mapCol')){mapMessage('请输入 row 和 col。',true);return;}var r=Number(value('mapRow')),c=Number(value('mapCol'));chooseCells(tileMap.visible.filter(function(a){return a.row===r&&a.col===c&&mapCount(a)>0;}),false);};
$('mapClear').onclick=function(){tileMap.selected.clear();$('mapMembers').replaceChildren();drawTileMap();};$('mapSelectVisible').onclick=function(){chooseCells(tileMap.visible.filter(function(c){return mapCount(c)>0;}),false);};
$('mapApply').onclick=function(){var ids=selectedMembers().map(function(m){return m.tile;});if(ids.length>500){mapMessage('一次最多筛选 500 个位置，请缩小框选范围或限定区域 / group。',true);return;}state.selection=ids;state.focusTile=null;state.page=0;$('search').value='';$('kind').value=value('mapKind');['proposal','pointing','region','variant'].forEach(function(k){$(k).value=value('map'+k[0].toUpperCase()+k.slice(1));filters(false);});$('tileMapDialog').close();loadPage();};
$('clearSelection').onclick=function(){state.selection=[];state.focusTile=null;state.page=0;loadPage();};
function mapExportFrame(selected){var d=tileMap.data,scope=d.scope,regions=selected?unique(selectedMembers().map(function(m){return m.region;})):d.parents.map(function(p){return p.region;});return {category:scope.category,region:regions.length===1?regions[0]:(scope.pointing&&scope.pointing!=='*'?scope.pointing+'_':'')+'multiple_regions'};}
function mapDownload(blob,name){var a=document.createElement('a'),url=URL.createObjectURL(blob);a.href=url;a.download=name;a.click();setTimeout(function(){URL.revokeObjectURL(url);},1000);}
$('mapExport').onclick=function(){mapDownload(new Blob([JSON.stringify({scope:tileMap.data.scope,bands:Array.from(tileMap.bands),coordinates:tileMap.data.coordinate_note,tiles:selectedMembers()},null,2)],{type:'application/json'}),exportFilename('selected_zarr_tiles',mapExportFrame(true),'json'));};
$('mapSave').onclick=function(){$('tileMapCanvas').toBlob(function(b){if(b)mapDownload(b,exportFilename('zarr_tile_index',mapExportFrame(false),'png'));});};
