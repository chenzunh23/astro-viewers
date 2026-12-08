'use strict';
var $=function(id){return document.getElementById(id);};
var state={options:null,category:'hsc_half',page:0,bands:new Set(),allBands:[],meta:new Map(),generation:0,detail:null,selection:[],focusTile:null};
function status(text,bad){$('status').textContent=text;$('status').classList.toggle('error',!!bad);}
async function api(path,query){var url=path+(query?'?'+new URLSearchParams(query):'');var r=await fetch(url);var j=await r.json();if(!r.ok)throw new Error(j.error||r.statusText);return j;}
function node(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function value(id){return $(id).value;}
function checked(id){return $(id).checked;}
function gaiaMode(){return ['cosmos','abell'].indexOf(state.category)>=0&&checked('gaiaMode');}
function magText(v){return typeof v==='number'&&Number.isFinite(v)?v.toFixed(2):'—';}
function gaiaText(rows,targetId){var ordered=(rows||[]).slice();if(targetId)ordered.sort(function(a,b){return Number(b.source_id===targetId)-Number(a.source_id===targetId);});return ordered.map(function(g){return (g.source_id===targetId?'中心目标 · ':'')+'Gaia '+g.source_id+' · RP='+magText(g.RP)+' · G='+magText(g.G);}).join('\n');}
function gaiaControls(){
 var active=gaiaMode();$('gaiaControls').hidden=['cosmos','abell'].indexOf(state.category)<0;
 $('ignoreLabel').textContent=active?'Ignore 区域（Zarr）':'Ignore 红叉';
 $('kind').querySelector('[value=grid]').disabled=false;$('kind').querySelector('[value=large_source]').textContent=active?'亮星特写 / 大源居中':'大源居中';
 ['proposal','region','variant'].forEach(function(k){$(k).closest('label').style.display=active?'none':'';if(active)$(k).value='*';});
 $('pointing').closest('label').style.display=active&&state.category==='abell'?'none':'';
 if(active&&state.category==='abell')$('pointing').value='*';
}
function currentCategory(){return state.options.categories.find(function(c){return c.id===state.category;});}
function unique(list){return Array.from(new Set(list)).sort(function(a,b){return String(a).localeCompare(String(b),undefined,{numeric:true});});}
function bandOrder(a,b){var order=['HSC-G','HSC-R','HSC-I','HSC-Z','HSC-Y','NB0387','NB0515','NB0816','NB0921','NB1010'];var x=order.indexOf(a),y=order.indexOf(b);if(x>=0&&y>=0)return x-y;return a.localeCompare(b,undefined,{numeric:true});}
function fillSelect(id,values,keep){var e=$(id),old=keep?e.value:'*';e.replaceChildren();var all=node('option',null,'全部');all.value='*';e.appendChild(all);values.forEach(function(v){var o=node('option',null,v===''?'默认 / 无分组':v);o.value=v;e.appendChild(o);});e.value=values.indexOf(old)>=0?old:'*';}
function filters(reset){
 gaiaControls();
 $('search').placeholder=state.category==='cosmos'?'r34c05 / 4000,17800 / x3584_y17408':'r07_c10 / x19588 / 400,800 / sample index';
 var rows=currentCategory().regions;fillSelect('proposal',unique(rows.map(function(r){return r.proposal;})),!reset);
 rows=rows.filter(function(r){return value('proposal')==='*'||r.proposal===value('proposal');});fillSelect('pointing',unique(rows.map(function(r){return r.pointing;})),!reset);
 rows=rows.filter(function(r){return value('pointing')==='*'||r.pointing===value('pointing');});fillSelect('region',unique(rows.map(function(r){return r.region;})),!reset);
 rows=rows.filter(function(r){return value('region')==='*'||r.region===value('region');});fillSelect('variant',unique(rows.map(function(r){return r.variant;})),!reset);
 var bands=[];rows.forEach(function(r){bands=bands.concat(JSON.parse(r.bands));});state.allBands=unique(bands);
 state.allBands.sort(bandOrder);if(reset||state.bands.size===0)state.bands=new Set(state.allBands);
 $('bands').replaceChildren();state.allBands.forEach(function(b){var l=node('label'),c=document.createElement('input');c.type='checkbox';c.checked=state.bands.has(b);c.onchange=function(){if(c.checked)state.bands.add(b);else state.bands.delete(b);loadPage();};l.append(c,document.createTextNode(b));$('bands').appendChild(l);});gaiaControls();
}
async function bootstrap(){
 try{var o=await api('/api/options');state.options=o;$('root').textContent=o.root;
  if(!o.status.ready){status('索引建立中：'+o.status.stores+' / '+(o.status.stores_total||'?')+' stores；'+o.status.samples+' 张。'+(o.status.error||''));setTimeout(bootstrap,2000);return;}
  $('categories').replaceChildren();o.categories.forEach(function(c){var b=node('button',c.id===state.category?'active':'',c.label+' · '+c.stores+' stores');b.onclick=function(){state.category=c.id;state.selection=[];state.focusTile=null;state.page=0;bootstrap();};$('categories').appendChild(b);});
  filters(true);legend();loadPage();
 }catch(e){status(e.message,true);}
}
function query(){return {category:state.category,proposal:value('proposal'),pointing:value('pointing'),region:value('region'),variant:value('variant'),kind:value('kind'),search:value('search'),size:value('size'),page:state.page,tiles:state.selection.join(','),gaia:gaiaMode()?'1':'0'};}
function imageQuery(view,channel){var q={source:value('source'),view:view||value('view'),channel:channel===undefined?value('channel'):channel,invert:checked('invert')?'1':'0',cmap:value('cmap'),custom:checked('custom')?'1':'0'};
 ['scale','low_pct','high_pct','low','high','log_a','stretch','q','anscombe','clip'].forEach(function(k){q[k]=value(k);});
 if(checked('dense')){q.source=value('denseBackground');q.view='dense_overlay';q.channel=1;q.scale='zscale';q.alpha=value('denseAlpha');}return q;}
function imageURL(token,q){return '/api/image?'+new URLSearchParams(Object.assign({token:token},q));}
function metadata(token){var key=token+':'+checked('ignore')+':'+gaiaMode();if(!state.meta.has(key))state.meta.set(key,api('/api/meta',{token:token,ignore:checked('ignore')?'1':'0',gaia:gaiaMode()?'1':'0'}));return state.meta.get(key);}
function svgNode(tag,attrs){var e=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.keys(attrs).forEach(function(k){e.setAttribute(k,attrs[k]);});return e;}
var DENSE_CENTER_COLORS={clean:'#006400',weak:'#0055ff',strict:'#ffff00'};
function drawSources(svg,meta){
 svg.replaceChildren();var h=meta.frame.h;
 function point(s,color,shape){var x=s.x,y=h-1-s.y;var g=svgNode('g',{'data-id':s.source_id,'data-source-class':s.class_id});
  if(shape){var ellipse=svgNode('ellipse',{cx:x,cy:y,rx:Math.max(.2,Math.abs(s.major)),ry:Math.max(.2,Math.abs(s.minor)),transform:'rotate('+(-s.theta*180/Math.PI)+' '+x+' '+y+')',fill:'none',stroke:color,'stroke-width':.85,'pointer-events':'visibleStroke'});ellipse.style.cursor='pointer';ellipse.onclick=function(e){e.stopPropagation();openMask(meta.frame.token||meta.token,s.source_id);};g.appendChild(ellipse);}
  else if(checked('centers')||s.class_id===5){g.appendChild(svgNode('path',{d:'M '+(x-3)+' '+y+' H '+(x+3)+' M '+x+' '+(y-3)+' V '+(y+3),stroke:color,'stroke-width':checked('dense')?1.5:1,'class':'sourceCenter'}));}
  if(checked('ids')&&(checked('shape')||checked('confidence')||checked('dense')&&checked('centers'))){var t=svgNode('text',{x:x+3,y:y-3,fill:color,'font-size':8,'paint-order':'stroke',stroke:'#000','stroke-width':1.4,'pointer-events':'all'});t.textContent=s.source_id;t.style.cursor='pointer';t.onclick=function(e){e.stopPropagation();openMask(meta.token,s.source_id);};g.appendChild(t);}
  svg.appendChild(g);
 }
 if(checked('dense')&&checked('centers')){
  var centerRows=new Map();
  meta.centers.concat(meta.shapes,meta.strict).forEach(function(s){var key=Number(s.source_id)>0?s.source_id:s.source_id+':'+s.x+':'+s.y;centerRows.set(key,s);});
  centerRows.forEach(function(s){point(s,s.class_id===1?DENSE_CENTER_COLORS.clean:s.class_id===2?DENSE_CENTER_COLORS.weak:DENSE_CENTER_COLORS.strict,false);});
 }
 if(!checked('dense')){
  if(checked('shape'))meta.shapes.forEach(function(s){point(s,s.class_id===1?'#00bb60':s.class_id===2?'#00d8ef':'#b040df',true);});
  else if(checked('ids')||checked('centers'))meta.centers.forEach(function(s){point(s,s.class_id===1?'#00bb60':'#00d8ef',false);});
  meta.strict.forEach(function(s){point(s,'#b040df',false);});
 }
 if(checked('ignore'))meta.ignore.forEach(function(s){var x=s.x,y=h-1-s.y;svg.appendChild(svgNode('path',{d:'M '+(x-3)+' '+(y-3)+' L '+(x+3)+' '+(y+3)+' M '+(x-3)+' '+(y+3)+' L '+(x+3)+' '+(y-3),stroke:'#ff3636','stroke-width':1.3}));});
 if(gaiaMode()&&checked('gaiaMarkers'))(meta.gaia||[]).forEach(function(g){var circle=svgNode('circle',{cx:g.x,cy:h-1-g.y,r:6,fill:'none',stroke:meta.target&&g.source_id===meta.target.source_id?'#ffd34d':'#eeeeee','stroke-width':1.2,'data-gaia-id':g.source_id});var title=svgNode('title',{});title.textContent=gaiaText([g]);circle.appendChild(title);svg.appendChild(circle);});
}
function makeStack(frame,view,channel,large){
 var stack=node('div','imageStack'),loader=node('div','loading','读取图片…'),base=new Image();stack.append(loader);var q=imageQuery(view,channel);base.src=imageURL(frame.token,q);base.alt=frame.band+' '+view;base.onload=function(){loader.remove();};base.onerror=async function(){loader.classList.add('bad');try{var r=await fetch(base.src),e=await r.json();loader.textContent=e.error||'图片加载失败';}catch(e){loader.textContent='图片加载失败';}};stack.appendChild(base);
 if(checked('dense')&&q.view!=='dense_overlay'){var d=new Image();d.src=imageURL(frame.token,{layer:'dense',alpha:value('denseAlpha')});stack.appendChild(d);}
 if(checked('confidence')&&!checked('dense')){var c=new Image();c.src=imageURL(frame.token,{layer:'confidence',alpha:.72});stack.appendChild(c);}
 if(gaiaMode()&&checked('ignore')&&!checked('dense')){var ig=new Image();ig.src=imageURL(frame.token,{layer:'ignore',alpha:.35});stack.appendChild(ig);}
 var svg=svgNode('svg',{viewBox:'0 0 '+frame.w+' '+frame.h});stack.appendChild(svg);
 metadata(frame.token).then(function(meta){meta.token=frame.token;drawSources(svg,meta);}).catch(function(e){stack.title='标签加载失败：'+e.message;});
 stack.onclick=function(){if(!large)openDetail(frame);};
 if(large){var timer;stack.onmousemove=function(e){var rect=stack.getBoundingClientRect(),x=(e.clientX-rect.left)/rect.width*frame.w,y=frame.h-1-(e.clientY-rect.top)/rect.height*frame.h;$('cursor').textContent='小块 x='+x.toFixed(1)+', y='+y.toFixed(1)+' · 像素坐标由 0 起算';clearTimeout(timer);timer=setTimeout(async function(){try{var p=await api('/api/pixel',{token:frame.token,x:x,y:y});$('cursor').textContent='小块 ('+p.x.toFixed(1)+', '+p.y.toFixed(1)+') · 完整坐标 ('+p.full_x.toFixed(1)+', '+p.full_y.toFixed(1)+') · ICRS '+p.ra.toFixed(7)+', '+p.dec.toFixed(7);}catch(e){}},250);};}
 stack._base=base;stack._svg=svg;return stack;
}
function views(){if(checked('dense'))return [{view:'dense_overlay',channel:1,label:'Dense · '+(value('denseBackground')==='fits'?'FITS zscale':'Zarr log')}];if(value('view')==='channels'&&value('source')==='zarr')return [{view:'gray',channel:0,label:'zscore'},{view:'gray',channel:1,label:'log'},{view:'gray',channel:2,label:'lupton'}];return [{view:value('view')==='channels'?'gray':value('view'),channel:Number(value('channel')),label:value('view')}];}
function makeBand(frame){var card=node('div','bandCard'),head=node('div','bandTitle');head.append(node('strong',null,frame.band),node('span','muted',frame.gaia_crop?'亮星居中特写':gaiaMode()?'Zarr #'+frame.i:'#'+frame.i));head.onclick=function(){openDetail(frame);};head.style.cursor='pointer';card.appendChild(head);if(gaiaMode())card.appendChild(node('div','gaiaSummary',gaiaText(frame.gaia,frame.target&&frame.target.source_id)));var vv=views(),wrap=node('div',vv.length===3?'channels':'');vv.forEach(function(v){var c=node('div');c.append(makeStack(frame,v.view,v.channel,false),node('div','channelLabel',v.label));wrap.appendChild(c);});card.append(wrap,node('div','tileNote',frame.name));
 if(value('view').indexOf('heat')>=0){var bar=node('div','colorbar'),img=new Image(),range=node('span');img.src='/api/colorbar?'+new URLSearchParams({cmap:value('cmap')});bar.append(range,img);card.appendChild(bar);var view=value('view'),source=value('source');metadata(frame.token).then(function(m){var c=m.input_clip_threshold;range.textContent=view==='confidence_heat'?'0 → 4':view==='dense_heat'?'0 → 8':view==='shape_weight_heat'?'0 → max weight':source==='zarr'?(-c)+' → '+c:'display 0 → 1';});}
 return card;}
async function loadPage(){
 var generation=++state.generation;$('fitsControls').style.display=value('source')==='fits'&&!checked('dense')?'flex':'none';$('channel').disabled=value('source')!=='zarr'||checked('dense');$('alphaValue').textContent=Number(value('denseAlpha')).toFixed(2);status('正在查找空间小块…');
 try{if(gaiaMode()){var gs=await api('/api/gaia/status');if(generation!==state.generation)return;if(!gs.ready){if(gs.error)throw new Error('Gaia 索引失败：'+gs.error);status('Gaia 索引建立中：'+gs.stores+'/'+(gs.stores_total||'?')+' stores · '+gs.frames+' 个匹配样本');setTimeout(function(){if(generation===state.generation)loadPage();},2000);return;}}
 var result=await api('/api/page',query());if(generation!==state.generation)return;$('tiles').replaceChildren();var pages=Math.max(1,Math.ceil(result.total/result.size));$('page').value=state.page+1;$('page').max=pages;$('pageInfo').textContent=(state.page+1)+' / '+pages+' 页 · '+result.total+' 个空间位置';$('prev').disabled=state.page===0;$('next').disabled=state.page+1>=pages;
  result.tiles.forEach(function(t){var section=node('section','tile'),head=node('div','tileHead');head.append(node('strong',null,(t.proposal?'P'+t.proposal+' / ':'')+t.pointing+' / '+t.region+' / '+t.kind),node('span','muted','x='+t.x+' y='+t.y+' · group '+(t.variant||'default')));if(t.grid_index){head.append(node('span','gaiaGridIndex',(gaiaMode()?(t.kind==='grid'?'Gaia 所在 Zarr 网格 ':'亮星特写 / Zarr 大源块 · 网格 '):t.kind==='grid'?'网格 ':'特写中心所在网格 ')+t.grid_index.label));}else if(state.category==='cosmos'&&t.kind==='grid'){head.append(node('span','muted','r'+String(Math.floor(t.y/t.frames[0].h)).padStart(2,'0')+' c'+String(Math.floor(t.x/t.frames[0].w)).padStart(2,'0')));}head.onclick=function(){var f=t.frames.find(function(f){return state.bands.has(f.band);});if(f)openDetail(f);};head.style.cursor='pointer';section.dataset.tile=t.tile;if(t.tile===state.focusTile)section.classList.add('focusedTile');section.appendChild(head);var grid=node('div','bandGrid'),map={};t.frames.forEach(function(f){map[f.band]=f;});state.allBands.filter(function(b){return state.bands.has(b);}).forEach(function(b){if(map[b])grid.appendChild(makeBand(map[b]));else grid.appendChild(node('div','bandCard missing',b+'：此位置未保留 Zarr 样本'));});section.appendChild(grid);$('tiles').appendChild(section);});
  status((result.total?'已加载 '+result.tiles.length+' 个位置。':'未找到保留样本；请检查 proposal / pointing / 区域 / 类型筛选。')+(result.search_note||'所有已选波段按空间坐标配对。点击图片查看源表与 mask。'));legend();$('selectionInfo').textContent=state.selection.length?'索引图筛选：'+state.selection.length+' 个位置':'';$('clearSelection').hidden=!state.selection.length;var focused=document.querySelector('.focusedTile');if(focused)focused.scrollIntoView({block:'center'});
 }catch(e){status(e.message,true);}
}
function legend(){var dense=[['clean','#00d940'],['weak shape','#33b3ff'],['ignore','#ff2e1f'],['background','#737373'],['center only','#c738ff'],['bright','#ffb800'],['strict ignore','#7a52ff'],['star wings','#a366ff']],core=[['confidence 1','#2673ff'],['2','#00f259'],['3','#ffd90d'],['4','#ff0d1a']];$('legend').replaceChildren();(checked('dense')?dense.concat(checked('centers')?[['中心 clean',DENSE_CENTER_COLORS.clean],['中心 weak shape',DENSE_CENTER_COLORS.weak],['中心 strict',DENSE_CENTER_COLORS.strict]]:[]):core.concat([['Kron clean','#00bb60'],['weak','#00d8ef'],['center only','#b040df']])).forEach(function(pair){var e=node('span'),s=node('i','swatch');s.style.background=pair[1];e.append(s,document.createTextNode(pair[0]));$('legend').appendChild(e);});}
function exportFilename(base,frame,extension){
 var category=frame.category||'',dataset=category.indexOf('hsc')===0?'HSC':category==='cosmos'?'COSMOS':category==='abell'?'Abell':category;
 var region=String(frame.region||'unknown_region').replace(/[\x00-\x1f\x7f<>:"/\\|?*]/g,'_');
 return base+(frame.gaia_crop?'_Gaia_'+frame.target.source_id:'')+'_'+dataset+'_'+region+'.'+extension;
}
async function exportStack(stack,name,frame){var canvas=document.createElement('canvas');canvas.width=512;canvas.height=512;var c=canvas.getContext('2d');for(var im of stack.querySelectorAll('img')){if(im.complete&&im.naturalWidth)c.drawImage(im,0,0,512,512);}var s=stack.querySelector('svg');if(s){var blob=new Blob([new XMLSerializer().serializeToString(s)],{type:'image/svg+xml'}),url=URL.createObjectURL(blob),img=new Image();await new Promise(function(resolve,reject){img.onload=resolve;img.onerror=reject;img.src=url;});c.drawImage(img,0,0,512,512);URL.revokeObjectURL(url);}var a=document.createElement('a');a.href=canvas.toDataURL('image/png');a.download=exportFilename(name,frame,'png');a.click();}
async function openDetail(frame){
 state.detail=frame;$('detailTitle').textContent=frame.band+' / '+frame.region+' / '+frame.name;$('detailImages').replaceChildren();views().forEach(function(v){var div=node('div'),stack=makeStack(frame,v.view,v.channel,true),button=node('button',null,'保存当前图');button.onclick=function(){exportStack(stack,frame.band+'_'+frame.i+'_'+v.label,frame);};div.append(stack,node('div','channelLabel',v.label),button);$('detailImages').appendChild(div);});
 $('detailLinks').replaceChildren();var reg=node('a',null,'下载 Zarr Kron REG（小块坐标）');reg.href='/api/reg?'+new URLSearchParams({token:frame.token});reg.download=exportFilename(frame.band+'_'+frame.i,frame,'reg');$('detailLinks').appendChild(reg);$('detail').showModal();$('metadata').textContent='读取源属性…';
 try{var m=await metadata(frame.token);if(state.detail.token!==frame.token)return;m.token=frame.token;state.detailMeta=m;if(gaiaMode()){$('detailTitle').textContent=frame.band+' / '+frame.region+' / '+frame.name+'\n'+(m.grid_index?'网格索引：'+m.grid_index.label+'\n':'')+gaiaText(m.gaia,m.target&&m.target.source_id);}$('ignoreNote').textContent=m.ignore_note;sourceTable();$('metadata').textContent=JSON.stringify({store:frame.path,sample:frame.i,FITS:m.image_fits,reference:m.reference_fits,sky_center:m.sky_center,scaling:m.scaling,raw_fits_note:m.raw_fits_note,dense_counts:m.dense_counts,confidence_counts:m.confidence_counts,segmentation_supervision:m.segmentation_supervision,gaia:m.gaia,target:m.target,label_coverage:m.label_coverage},null,2);}catch(e){$('metadata').textContent=e.message;}
}
function sourceTable(){var m=state.detailMeta;if(!m)return;var rows=m.shapes.concat(m.strict,m.ignore),q=value('sourceSearch').trim();rows=rows.filter(function(r){return !q||r.source_id.indexOf(q)>=0;});$('sourceCount').textContent=rows.length+' 个源（最多显示 300；点击源查看 mask）';$('sourceTable').replaceChildren();rows.slice(0,300).forEach(function(s){var tr=node('tr');[s.source_id,s.class_id,s.x.toFixed(2)+', '+s.y.toFixed(2),s.major===undefined?'—':s.major.toFixed(2)+', '+s.minor.toFixed(2),s.theta===undefined?'—':(s.theta*180/Math.PI).toFixed(1)].forEach(function(v){tr.appendChild(node('td',null,String(v)));});tr.onclick=function(){openMask(state.detail.token,s.source_id);};$('sourceTable').appendChild(tr);});}
function photometryTitle(p){if(!p)return '';function fmt(v){return typeof v==='number'&&Number.isFinite(v)?v.toFixed(2):'N/A';}return (p.detection_only?'Kron mag [det]':'Kron mag')+'='+fmt(p.kron_mag)+' · '+p.comparison_label+'='+fmt(p.comparison_mag);}
async function openMask(token,sid){
 $('maskTitle').textContent='Source '+sid;$('maskPanels').replaceChildren(node('p',null,'正在读取官方 / Zarr mask…'));$('maskNote').textContent='';if(!$('maskDialog').open)$('maskDialog').showModal();
 try{var only=gaiaMode()?'1':'0';var result=await api('/api/mask',{token:token,sid:sid,gaia:only});$('maskTitle').textContent='Source '+sid+' · '+result.band+' · '+result.region+' · '+photometryTitle(result.photometry);$('maskPanels').replaceChildren();$('maskNote').textContent=result.note||'';if(!result.available){$('maskPanels').appendChild(node('p',null,result.message||'mask不可用'));return;}
 result.panels.forEach(function(p){var div=node('div'),img=new Image();img.src='/api/mask_image?'+new URLSearchParams({token:token,sid:sid,view:p.view,gaia:only});img.alt=p.title;div.append(node('h3',null,p.title),img);$('maskPanels').appendChild(div);});
 }catch(e){$('maskPanels').replaceChildren(node('p','error',e.message));}
}
['proposal','pointing','region','variant'].forEach(function(id){$(id).onchange=function(){state.selection=[];state.focusTile=null;filters(false);state.page=0;loadPage();};});
$('kind').onchange=function(){state.selection=[];state.focusTile=null;state.page=0;loadPage();};$('size').onchange=function(){state.focusTile=null;state.page=0;loadPage();};
$('load').onclick=function(){state.selection=[];state.focusTile=null;state.page=0;loadPage();};$('search').onkeydown=function(e){if(e.key==='Enter')$('load').click();};$('prev').onclick=function(){state.page--;loadPage();};$('next').onclick=function(){state.page++;loadPage();};$('page').onchange=function(){state.page=Math.max(0,Number(value('page'))-1);loadPage();};
$('apply').onclick=loadPage;$('allBands').onclick=function(){state.bands=new Set(state.allBands);filters(false);loadPage();};
function denseMode(on,inheritSource){$('dense').checked=on;if(on){if(inheritSource)$('denseBackground').value=value('source');$('source').value=value('denseBackground');$('view').value='dense_overlay';$('channel').value='1';$('scale').value='zscale';$('invert').checked=false;$('confidence').checked=false;$('shape').checked=false;}else if(value('view')==='dense_overlay')$('view').value='gray';}
['source','view'].forEach(function(id){$(id).onchange=function(){if(id==='view'){if(value('view')==='dense_overlay')denseMode(true,true);else{denseMode(false,false);if(['channels','rgb'].indexOf(value('view'))>=0)$('source').value='zarr';}}else if(checked('dense'))denseMode(true,true);loadPage();};});
$('dense').onchange=function(){denseMode(checked('dense'),true);loadPage();};
$('denseBackground').onchange=function(){denseMode(true,false);loadPage();};
['confidence','shape'].forEach(function(id){$(id).onchange=function(){if(checked(id))denseMode(false,false);loadPage();};});
['ignore','ids','centers','invert'].forEach(function(id){$(id).onchange=loadPage;});
$('denseAlpha').oninput=function(){$('alphaValue').textContent=Number(this.value).toFixed(2);};$('denseAlpha').onchange=loadPage;
$('gaiaMode').onchange=function(){state.selection=[];state.focusTile=null;state.page=0;state.meta.clear();$('kind').value='all';$('search').value='';gaiaControls();filters(false);if(gaiaMode()&&state.category==='cosmos'&&value('pointing')==='*'&&$('pointing').options.length>1)$('pointing').selectedIndex=1;filters(false);loadPage();};
$('gaiaMarkers').onchange=loadPage;
$('closeDetail').onclick=function(){$('detail').close();};$('sourceSearch').oninput=sourceTable;
$('lookupMask').onclick=function(){if(state.detail&&value('sourceSearch').trim())openMask(state.detail.token,value('sourceSearch').trim());};
$('closeMask').onclick=function(){$('maskDialog').close();};
$('refresh').onclick=async function(){await fetch('/api/reindex',{method:'POST'});state.meta.clear();bootstrap();};
bootstrap();
