'use strict'
const $ = id => document.getElementById(id)
const qsa = (selector,root=document) => Array.from(root.querySelectorAll(selector))
const esc = x => String(x??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]))
const mono = x => `<span class="code">${esc(x)}</span>`
const fmt = (x,n=0) => x==null?'—':Number(x).toFixed(n)
const pad = x => String(x).padStart(2,'0')
const stamp = x => x?String(x).replace('T',' ').slice(0,19):'—'
const units = ms => ms==null?'—':ms>=1000?`${fmt(ms/1000,2)} s`:`${fmt(ms)} ms`
const shortTime = f => !f?.captured_at?'无采集时基':/^[0-9.]+$/.test(f.captured_at)?`T +${fmt(f.seconds,2)} s`:f.captured_at.slice(11,23).split('+')[0]
const symbols = {
  picture:'M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M3 17l5-5 4 4 3-3 6 6 M15 8a1.5 1.5 0 1 1 0 .01z',
  folder:'M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v2M3 7v11a2 2 0 0 0 2 2h14l3-10H6L4 18',
  layers:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  play:'M6 4a1 1 0 0 1 1.6-.8L21 12 7.6 20.8A1 1 0 0 1 6 20Z',
  refresh:'M4 9a8.3 8.3 0 0 1 14-3l2 2 M20 3v5h-5 M20 15a8.3 8.3 0 0 1-14 3l-2-2 M4 21v-5h5',
  reset:'M3 10a9 9 0 1 1 1.3 7 M3 4v6h6 M12 8v5l3 2',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
  upload:'M12 16V4m-5 5 5-5 5 5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3',
  shield:'M12 2 3 6v5q0 7 9 11 9-4 9-11V6Z M8 12l3 3 5-6',
  tune:'M3 6h7m4 0h7M3 12h3m4 0h11M3 18h11m4 0h3 M10 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M6 12a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M14 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
  eye:'M2 12Q12-3 22 12 12 27 2 12Z M9 12a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  help:'M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0 M9 9a3 3 0 1 1 5 2l-2 2v1 M12 17h.01',
  enlarge:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  target:'M5 12a7 7 0 1 0 14 0 7 7 0 1 0-14 0 M2 12h6m8 0h6M12 2v6m0 8v6 M12 12h.01',
  lock:'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2 M7 10V7a5 5 0 0 1 10 0v3 M12 15v2',
  left:'M15 5l-7 7 7 7',right:'M9 5l7 7-7 7',plus:'M12 4v16M4 12h16',
  close:'M5 5l14 14M19 5 5 19',
  search:'M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0m12 5 6 6',
  check:'M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0 M8 12l3 3 5-6',
  alert:'M3 20q-2 0-1-2L11 3q1-2 2 0l9 15q1 2-1 2z M12 9v4m0 3h.01',
  clock:'M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0 M12 7v5l3 2',
  pin:'M12 22S4 14 4 9a8 8 0 1 1 16 0c0 5-8 13-8 13 M9 9a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  inspect:'M3 10V4h6m6 0h6v6m0 4v6h-6m-6 0H3v-6 M8 12l3 3 5-6',
  chip:'M6 5h12v14H6z M9 2v3m6-3v3M9 19v3m6-3v3M3 9h3m-3 6h3m12 0h3m-3-6h3 M10 10h4v4h-4z',
  edit:'M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M17 4l3 3m-10 7 1-4 7-7q1-1 2 0l1 1q1 1 0 2l-7 7-4 1z',
  bin:'M4 6h16M9 6V3h6v3M6 6l1 14a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-14 M10 10v7m4-7v7',
  time:'M5 3v18M19 3v18M3 8h18M3 16h18',
  list:'M8 6h13M8 12h13M8 18h13 M3 6h.5 M3 12h.5 M3 18h.5',
  file:'M5 2h9l5 5v15H5z M14 2v6h5M8 12h8M8 16h8',
  blank:'M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5M8 12h8'
}
const icon = name => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${symbols[name]||symbols.picture}"/></svg>`
const button=(act,text,ico='',style='',extra='')=>`<button class="btn ${style}" data-act="${act}" ${extra}>${ico?icon(ico):''}${esc(text)}</button>`
const ibtn=(act,text,ico,disabled=false)=>`<button class="iconbtn" data-act="${act}" title="${esc(text)}" aria-label="${esc(text)}" ${disabled?'disabled':''}>${icon(ico)}</button>`
const badge=(text,tone='')=>`<span class="pill ${tone}">${esc(text)}</span>`
const cfgLabel = {fusion:'联合研判',pose:'姿态与语义',shared:'YOLO26m 对照'}
const modeLabel={infer:'新推理',force:'强制重推',recompute:'规则复算',append:'续接后图'}
const sourceLabel={synthetic:'合成图片',public:'授权公开图片',consent:'经同意自摄'}
const verdictLabels={
  candidate:['单图姿态候选','缺少前后过程，需人工复核','amber','alert'],
  alert:['疑似肢体冲突','仅作提示，请结合前后图片复核','amber','alert'],
  clear:['当前未触发','判据未达到提示条件','mint','check'],
  uncertain:['证据不足','关键点质量或有效目标不足','blue','help'],
  quality:['画质不足','请更换清晰图片后重试','blue','picture'],
  empty:['未检出人体','缺少可用的交互目标','blue','search'],
  one:['只检出一人','缺少第二个可见目标','blue','search']
}
const state={
  model:null, profile:'fusion', profiles:cfgLabel, threshold:68, fight:.30, run:null, staged:null,
  busy:false, pos:0, eventId:null, panel:'work', timeline:'window', latency:null, activeKey:null,
  loader:null, history:null, privacy:false, dialog:'', fileSet:null, lastError:'', timer:null
}
const current=()=>state.run?.frames?.[state.pos]
const selectedEvent=()=>state.run?.events?.find(e=>e.id===state.eventId)||null
const activeFrames=()=>state.run?.frames||state.staged?.preview||[]
const reviewLabel=e=>e?.review?.decision||'待复核'
const eventKind=e=>e?.kind==='candidate'?'单图候选':'连续事件'
const stageFrame=()=>activeFrames()[state.pos]

function boxDrawing(frame){
  const v=frame?.vision
  if(!v)return ''
  const w=v.width,h=v.height,scale=Math.max(w/820,h/405),font=12.8*scale,stroke=1.65*scale
  let shapes=''
  function box(b,color,label='',dashed=false,corner=false){
    const [x,y,r,bottom]=b, bw=r-x,bh=bottom-y
    const gap=Math.min(16*scale,bw/3,bh/3)
    if(corner) shapes+=`<path d="M${x} ${y+gap}v-${gap}h${gap}M${r-gap} ${y}h${gap}v${gap}M${r} ${bottom-gap}v${gap}h-${gap}M${x+gap} ${bottom}h-${gap}v-${gap}" stroke="${color}" stroke-width="${stroke*1.6}" fill="none"/>`
    shapes+=`<rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="${2*scale}" fill="none" stroke="${color}" stroke-width="${stroke}" stroke-opacity="${corner?.55:1}" ${dashed?`stroke-dasharray="${5*scale} ${4*scale}"`:''}/>`
    if(label){
      const tw=font*(label.length*.63+1.1), tx=Math.max(0,Math.min(w-tw,x))
      const outer=label.startsWith('fight')
      const ty=outer?Math.max(0,y-font*3.4):y>font*1.8?y-font*1.5:y+1
      shapes+=`<rect x="${tx}" y="${ty}" width="${tw}" height="${font*1.5}" rx="${scale*3}" fill="${color}"/><text x="${tx+.42*font}" y="${ty+font*1.1}" font-family="Consolas,monospace" fill="#091720" font-weight="bold" font-size="${font}">${esc(label)}</text>`
    }
  }
  if($('area').checked)for(const c of frame.decision.candidates){
    if(v.profile!=='shared')box(c.region,'#ffb754','',true,true)
  }
  v.people.forEach((p,i)=>{
    const color=['#71ecc9','#82ceff','#ccb2ff','#efe589'][i%4]
    if($('boxes').checked)box(p.box,color,`${pad(i+1)}  ${fmt(p.score*100)}%`,false,true)
    if(!$('bones').checked)return
    const pts=p.joints
    for(const [a,b] of [[0,1],[0,2],[1,3],[2,4],[3,5],[0,6],[1,7],[6,7],[6,8],[8,10],[7,9],[9,11]]){
      const u=pts[a],z=pts[b]
      if(Math.min(u[2],z[2])<.27)continue
      shapes+=`<line x1="${u[0]}" y1="${u[1]}" x2="${z[0]}" y2="${z[1]}" stroke="${color}" stroke-width="${stroke*1.35}" stroke-linecap="round"/>`
    }
    for(const [x,y,s] of pts)if(s>=.27)shapes+=`<circle cx="${x}" cy="${y}" r="${3.25*scale}" fill="${color}" stroke="#17232d" stroke-width="${stroke*.75}"/>`
  })
  if($('area').checked && v.fight){
    const min=state.run.snapshot.fight_threshold
    for(const det of v.fight.candidates)if(det.score>min)box(det.box,'#ffb754',`fight ${fmt(det.score*100,1)}%`,false,true)
  }
  return `<svg class="photo overlay" aria-hidden="true" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet">${shapes}</svg>`
}

function imageFigure(frame,overlay=true){
  if(!frame)return ''
  return `<img class="photo" alt="${esc(frame.name)}" src="${esc(frame.image)}" draggable="false" data-act="zoom">${overlay?boxDrawing(frame):''}`
}
function drawStage(){
  const frame=stageFrame(),frames=activeFrames(),ev=selectedEvent()
  $('frameTitle').textContent=frame?`图像 ${pad(state.pos+1)} / ${pad(frames.length)}`:'图像工作区'
  $('frameTag').textContent=frame?.name||''
  $('frameTag').title=frame?.name||''
  $('zoom').disabled=!frame
  if(!frame){
    $('stage').innerHTML=`<div class="empty-stage"><div class="upload-symbol">${icon('upload')}</div>
      <h2>拖入图片，开始本地分析</h2>
      <p>支持 JPG、PNG、WebP、BMP 静态图<br>连续图片需附带采集顺序和时间清单</p>
      <div class="group">${button('choose','选择图片','picture','primary','data-stop')}${button('group','导入图组','folder','','data-stop')}</div></div>`
    $('stageFoot').innerHTML=`<span class="inline">${icon('lock')} 图片仅留在本机</span><button class="text-action" data-act="help">查看导入规范 ${icon('right')}</button>`
    return
  }
  const f=current()
  const trigger=ev?.k===state.pos
  const source=f?sourceLabel[state.run.source]:sourceLabel[state.staged.source]
  const badgeText=trigger?(ev.kind==='candidate'?'单图候选':'触发图'):f?source:'待分析'
  const time=f?(f.captured_at?shortTime(f):`${f.width} × ${f.height}`):'PREVIEW'
  $('stage').innerHTML=imageFigure(frame)+`<span class="stage-badge ${trigger?'amber':f?'':'mint'}">${trigger?icon('target'):icon('picture')} ${esc(badgeText)}</span><span class="stage-badge right">${esc(time)}</span>`
  const place=f?f.site_id==='—'?source:`${f.site_name} · ${f.site_id}`:source+' · 清单待校验'
  $('stageFoot').innerHTML=`<span class="inline grow">${icon('pin')}<span class="truncate" title="${esc(place)}">${esc(place)}</span></span>
    <span class="inline">${ev?button('locate','定位触发','target','textbtn slim'):''}${ibtn('prev','上一张（←）','left',state.pos<=0)}
    <b class="mono">${pad(state.pos+1)} / ${pad(frames.length)}</b>
    ${ibtn('next','下一张（→）','right',state.pos>=frames.length-1)}</span>`
}
function drawVerdict(){
  const f=current(),r=state.run,e=selectedEvent(),view=$('verdict')
  if(!f){
    const staged=state.staged
    view.innerHTML=`<div class="verdictHead"><h2>分析判据</h2>${badge(cfgLabel[state.profile]||state.profile,'blue')}</div>
      <div class="result"><div class="verdict-mark">${icon(staged?'picture':'inspect')}</div>
      <div><h1>${state.busy?'本机分析中':staged?'已导入，等待分析':'等待导入'}</h1><p>${staged?'确认来源后运行本机视觉模型':'支持临时换图与同场景有序图片组'}</p></div></div>
      ${staged?`<div class="callout">已选择 ${staged.preview.length} 张图片 · ${sourceLabel[staged.source]}<br>${esc(staged.note||'图片仅用于本机人工复核')}</div><div class="rationale"><h3>当前设置</h3>${listReasons([cfgLabel[state.profile],`规则阈值 ${state.threshold}，仅供人工复核`,'每张输入独立推理，不使用历史识别结果'])}</div>${button('analyze','开始分析','play','primary block','data-stop')}`:
      `<div class="rationale"><h3>选择本机素材</h3><p>点击上方「换图」导入已获授权的单图，或点击「导入图组」选择同一场景的连续静态图与 CSV 时间清单。</p></div>`}`
    return
  }
  const d=f.decision,v=f.vision,t=f.timing
  const [label,sub,tone,mark]=verdictLabels[d.status]||verdictLabels.uncertain
  const shared=v.profile==='shared'
  const first=shared?fmt(v.fight?.peak*100,1):fmt(d.score)
  const shownReasons=d.reasons.filter(x=>!x.startsWith('单图只能')).slice(0,3)
  const flags=f.event_ids?.length>0
  const related=!!e&&f.segment===e.segment&&(e.slots.includes(state.pos)||flags)
  const promptText=related?(e.review?e.review.decision:'待复核'):r.mode==='recompute'?'规则复算':r.is_sequence?'图组':'单图'
  const profile=cfgLabel[r.snapshot.profile]||cfgLabel.pose
  const timingTitle=t.new_inference?'本图处理':'规则复算'
  const activity=!t.new_inference?'未调用模型':v.fight?
    `fight 峰值 ${v.fight.peak>0&&v.fight.peak<.0001?Number(v.fight.peak).toExponential(1):fmt(v.fight.peak,4)}`:'ONNX CPU'
  view.innerHTML=`<div class="verdictHead"><div class="inline"><h2>分析判据</h2><span class="subtle">${esc(profile)}</span></div>${badge(promptText,related&&!e.review?'amber':related?'mint':'blue')}</div>
    <div class="result"><div class="verdict-mark ${tone}">${icon(mark)}</div><div><h1 class="${tone}">${label}</h1><p>${sub}</p></div></div>
    <div class="metrics">
      <div><label>${shared?'fight 检测分':'规则评分'}</label><strong class="${tone}">${first}</strong><small>${shared?'%':'/ 100'}</small></div>
      <div><label>${shared?'有效框':'检出人体'}</label><strong>${shared?d.candidates.length:v.people.length}</strong><small>${shared?'个':'人'}</small></div>
      <div><label>${timingTitle}</label><strong>${fmt(t.processing)}</strong><small>ms</small></div>
    </div>
    <div class="rationale">
      <div class="between"><h3>${d.hit?'触发依据':'判读依据'}</h3><span class="tiny">${shared?'置信度阈值 '+fmt(r.snapshot.fight_threshold,2):'生效阈值 '+r.threshold}</span></div>
      ${listReasons(shownReasons,tone)}
    </div>
    <div class="runline"><span class="truncate code">${related?e.id:r.id}</span><span>${modeLabel[r.mode]} · ${activity}</span></div>
    <div class="verdict-actions">${button('details','本次推理','chip','') }
      ${related?button('review',e.review?'查看复核':'人工复核','edit',e.review?'tint':'warm',`data-id="${e.id}" data-stop`):button('settings','调整参数','tune','tint','data-stop')}</div>`
}
function listReasons(items,tone=''){
  return `<ul class="reasons ${tone}">${items.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>`
}
function singleSummary(f){
  const v=f.vision,t=f.timing
  const items=t.new_inference?[
    ...(v.fight?[['YOLO26m',units(v.ms.shared)]]:[]),
    ...(v.profile!=='shared'?[['YOLOX-S',units(v.ms.detector)],['RTMPose-m',v.people.length?units(v.ms.pose):'跳过'],
      ['SigLIP 2',v.ms.semantics?units(v.ms.semantics):'跳过']]:[]),
    ['视觉总用时',units(t.vision)]
  ]:[['复用批次',state.run.parent_id],['新模型调用','0 次'],['复算耗时',fmt(t.rules+t.window,2)+' ms']]
  return `<div class="single-summary"><div class="single-note"><b>${icon('chip')} ${t.new_inference?'单图推理分段耗时':'原始输出复算'}</b>
    <span class="subtle">单图缺少前后过程，无法形成连续事件。</span></div>
    ${items.map(([k,v])=>`<div><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join('')}</div>`
}
function drawStrip(){
  const frames=activeFrames(),r=state.run,e=selectedEvent()
  const win=e?.kind==='event' && state.timeline==='window'
  $('window').disabled=!e||e.kind==='candidate'
  $('window').classList.toggle('chosen',win)
  $('all').classList.toggle('chosen',!win)
  $('all').disabled=!frames.length
  $('append').hidden=!r?.is_sequence||r.mode==='recompute'||r.status!=='done'
  if(!frames.length){
    $('strip').innerHTML=`<div class="empty-strip">${icon('time')} <span>触发后按同一图组保留前 5 张、触发图和后 5 张</span></div>`
    $('evidenceStats').innerHTML=''
    $('eventNote').innerHTML=''
    return
  }
  const single=e?.kind==='candidate'
  const windowMode=win&&!single
  const first=Math.max(0,Math.min(state.pos-5,frames.length-11))
  const slots=windowMode?e.slots:Array.from({length:Math.min(11,frames.length)},(_,j)=>j+first)
  $('evidenceStats').innerHTML=windowMode?
    `<span class="subtle">前图 ${mono(e.before+'/5')}　·　后图 ${mono(e.after+'/5')}</span>${badge(e.evidence_status,e.complete?'mint':'amber')}`:
    `<span class="subtle">${single?'单图候选，无前后图':''}</span>`
  if(!windowMode&&!single)$('evidenceStats').innerHTML=`<span class="subtle">${r?.is_sequence?'同组图片':'当前输入'} · ${frames.length} 张</span>`
  $('strip').innerHTML=slots.map((idx,j)=>{
    if(idx==null||!frames[idx]){
      const pending=j>5&&e?.k+j-5>=frames.length
      return `<div class="tile missing" title="${pending?'后图未到':'边界或图序中断'}">${icon('blank')}<span>${j>5?'+':''}${j-5} · ${pending?'待补齐':'缺图'}</span></div>`
    }
    const f=frames[idx],trigger=e?.k===idx,offset=j-5
    const title=`${f.sequence_id||''} #${f.frame_id??idx+1} ${f.name} ${f.captured_at||''}`
    const off=windowMode?`${offset>0?'+':''}${offset}`:''
    const tm=f.captured_at?/^[0-9.]+$/.test(f.captured_at)?fmt(f.seconds,2)+'s':f.captured_at.slice(11,19):''
    return `<button data-act="frame" data-pos="${idx}" class="tile ${state.pos===idx?'current':''} ${trigger?'trigger':''}" title="${esc(title)}" aria-label="查看第 ${f.frame_id??idx+1} 张">
      <img src="${esc(f.thumb||f.image)}" alt="" draggable="false">
      ${trigger||off?`<span class="offset">${trigger?(single?'候选':'触发'):off}</span>`:''}
      <span class="caption"><b>#${pad(f.frame_id??idx+1)}</b><span class="atime">${esc(tm)}</span></span></button>`
  }).join('')
  const f=current()
  const strip=$('strip')
  if(f && !r.is_sequence && frames.length===1)strip.insertAdjacentHTML('beforeend',singleSummary(f))
  const active=strip.querySelector('.tile.current')
  if(active && strip.scrollWidth>strip.clientWidth){
    if(active.offsetLeft<strip.scrollLeft)strip.scrollLeft=active.offsetLeft-5
    else if(active.offsetLeft+active.offsetWidth>strip.scrollLeft+strip.clientWidth)
      strip.scrollLeft=active.offsetLeft+active.offsetWidth-strip.clientWidth+5
  }
  const left=r?.warnings?.length?`<button class="text-action amber" data-act="details">${r.warnings.length} 处连续性提示 · 查看</button>`:
    f?`<span class="truncate">${esc(f.sequence_id)}　·　${esc(f.time_source)} ${esc(f.captured_at)}　·　${esc(f.name)}</span>`:'<span>尚未分析，时间以导入清单为准</span>'
  const latency=r&&state.latency?.id===r.id?`　·　操作到呈现 ${units(state.latency.ms)}`:''
  $('eventNote').innerHTML=`${left}<span>${r?`双击缩略图查看原图　·　${r.status==='running'?'推理中':'整批 '+units(r.total_ms)}<span id="elapsedValue">${latency}</span>`:'点击缩略图预览'}</span>`
}
function drawQueue(){
  const rows=state.run?.events||[]
  const count=rows.filter(e=>!e.review).length
  $('queueCount').textContent=rows.length?`本批 ${rows.length} 条 · ${count} 条待复核`:'本批暂无待复核提示'
  $('queue').innerHTML=rows.map(e=>{
    const f=state.run.frames[e.k]
    return `<div class="queue-row">
      <button class="text-action" data-act="event" data-id="${e.id}">${mono(e.id)}</button>
      <span class="truncate">${esc(f.site_name)} · #${pad(f.frame_id)}</span>
      <span class="truncate">${esc(shortTime(f))}</span>
      <span>${e.kind==='candidate'?'单图候选':`前 ${e.before}　后 ${e.after} 张`}</span>
      ${badge(reviewLabel(e),e.review?'mint':'amber')}
      ${button('review',e.review?'查看复核':'开始复核','edit','slim',`data-id="${e.id}" data-stop`)}
    </div>`
  }).join('')
}
function updateActions(){
  qsa('[data-stop]').forEach(b=>b.disabled=state.busy)
  $('force').disabled=state.busy||!state.run||state.run.status!=='done'
  $('export').disabled=state.busy||!state.run
  $('analyze').disabled=state.busy||!state.staged
  $('thresholdLabel').innerHTML=icon('tune')+esc(state.profile==='shared'?'置信度 '+fmt(state.fight,2):'规则阈值 '+state.threshold)
}
function draw(){
  drawStage()
  drawVerdict()
  drawStrip()
  drawQueue()
  updateActions()
}
function navigate(index){
  const frames=activeFrames()
  if(index<0||index>=frames.length)return
  state.pos=index
  if(state.timeline==='all'){
    const match=state.run?.events.find(e=>e.k===index)
    if(match)state.eventId=match.id
  }else if(selectedEvent()&&!selectedEvent().slots.includes(index))state.timeline='all'
  draw()
  if(state.dialog==='zoom')openZoom()
  if(state.dialog==='details')openDetails(state.detailsTab||'chain')
}
function focusEvent(id){
  const e=state.run?.events.find(e=>e.id===id)
  if(!e)return
  state.eventId=e.id
  state.pos=e.k
  state.timeline=e.kind==='event'?'window':'all'
  draw()
}
