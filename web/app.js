'use strict'
const uid=()=>crypto.randomUUID()
const jsonPost=body=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
async function api(path,opt={}){
  const r=await fetch(path,{cache:'no-store',...opt})
  let value
  try{value=await r.json()}catch{throw new Error('本机服务没有返回有效数据，请确认服务已开启。')}
  if(!r.ok)throw new Error(value.error||value.detail||'本次请求失败，请重试。')
  return value
}
function fail(err){
  const msg=err?.message==='Failed to fetch'?'本机服务连接失败。请检查启动窗口后重试。':String(err?.message||err)
  if($('dialog').open && $('dialogError')){
    $('dialogError').textContent=msg
    $('dialogError').hidden=false
    $('dialogError').scrollIntoView({block:'nearest'})
    return
  }
  $('error').innerHTML=icon('alert')+`<p>${esc(msg)}</p>`+
    (state.staged?button(state.staged.files.length>1?'group':'choose','重新选择','picture','slim'):'' )+
    button('retry-model','检查模型','refresh','slim')+ibtn('dismiss','隐藏信息','close')
  $('error').hidden=false
}
function toast(text){
  clearTimeout(state.timer)
  $('toast').textContent=text
  $('toast').hidden=false
  state.timer=setTimeout(()=>$('toast').hidden=true,3200)
}
async function refreshHealth(profile){
  const h=await api('/api/health'+(profile?'?profile='+encodeURIComponent(profile):''))
  state.model=h.model
  state.profiles=h.profiles||cfgLabel
  state.profile=h.model.profile
  $('health').classList.toggle('bad',!h.model.ready)
  $('health').querySelector('span').textContent=h.model.ready?'本机离线 · CPU':'权重未加载'
  $('health').title=h.model.ready?`ONNX Runtime ${h.model.ort} · ${cfgLabel[state.profile]}`:h.model.error
  if(!h.model.ready)fail(h.model.error)
  else $('error').hidden=true
  if(!state.run)drawVerdict()
  updateActions()
  return h
}

function releasePreview(){
  for(const item of state.staged?.preview||[])URL.revokeObjectURL(item.image)
  state.staged=null
}
function clearView(){
  if(state.busy)return
  releasePreview()
  state.run=null
  state.pos=0
  state.eventId=null
  state.latency=null
  state.timeline='window'
  delete $('workspace').dataset.rendered
  delete $('workspace').dataset.elapsed
  $('error').hidden=true
  draw()
}
function setRun(r,retain=false){
  const selected=retain?selectedEvent()?.id:null
  const oldPos=state.pos
  state.run=r
  const ev=r.events.find(e=>e.id===selected)||r.events[0]
  state.pos=retain&&selected&&r.frames[oldPos]?oldPos:(ev?.k??0)
  state.eventId=ev?.id||null
  state.timeline=ev?.kind==='event'?'window':'all'
  draw()
}
function switchPanel(name){
  state.panel=name
  $('history').hidden=name!=='history'
  $('workspace').hidden=name==='history'
  $('nav-log').classList.toggle('current',name==='history')
  $('nav-work').classList.toggle('current',name==='work')
  window.scrollTo({top:0})
}
async function getHistory(show=false){
  if(show){closeDialog();switchPanel('history')}
  const params=new URLSearchParams({q:$('search').value,status:$('filter').value,limit:'300'})
  const data=await api('/api/runs?'+params)
  state.history=data
  $('pendingCount').textContent=data.stats.pending||''
  $('historyStats').textContent=`本机 SQLite · ${data.stats.batches} 个批次 · ${data.stats.events} 条候选与提示 · ${data.stats.pending} 条待复核`
  $('historyList').innerHTML=data.runs.length?`<div class="table-scroll"><table><thead><tr>
     <th>批次 / 输入</th><th>处理时间</th><th>方式</th><th>图数</th><th>事件与人工结论</th><th>处理用时</th><th>操作</th></tr></thead><tbody>
     ${data.runs.map(r=>`<tr><td><button class="text-action" data-act="load" data-id="${r.id}" data-stop>${mono(r.id)}</button>
       <span class="subtle truncate" title="${esc(r.title)}">${esc(r.title)}</span></td>
       <td class="code">${esc(stamp(r.created))}</td>
       <td>${modeLabel[r.mode]}<br><span class="tiny">${sourceLabel[r.source]}</span></td>
       <td>${r.count}/${r.total}</td><td>${r.status==='failed'?badge('未完整保存','amber'):r.status==='running'?badge('分析中','blue'):''}
       ${r.events.map(e=>`<button data-act="load" data-id="${r.id}" data-eid="${e.id}" data-stop>${badge(e.id+' · '+e.decision,e.decision==='待复核'?'amber':'mint')}</button>`).join('')||'无提示'}</td>
       <td class="code">${units(r.total_ms)}</td><td><div class="inline">${button('load','查看','eye','slim',`data-id="${r.id}" data-stop`)}<button data-act="remove" class="iconbtn" title="清理此批次" aria-label="清理此批次" data-id="${r.id}" data-stop>${icon('bin')}</button></div></td></tr>`).join('')}</tbody></table></div>`:
       '<div class="empty-stage"><p>暂无匹配的本机记录</p></div>'
  updateActions()
}
async function loadRun(id,eid){
  if(state.busy)return
  const r=await api('/api/runs/'+id)
  releasePreview()
  state.latency=null
  state.threshold=r.threshold
  state.fight=r.snapshot.fight_threshold??.3
  const newProfile=r.snapshot.profile||'pose'
  if(state.profile!==newProfile)await refreshHealth(newProfile)
  closeDialog()
  switchPanel('work')
  $('error').hidden=true
  setRun(r)
  if(eid)focusEvent(eid)
  if(r.error)fail(r.error)
}
function openRemove(id){
  showDialog('remove','清理本机批次',`<div class="callout amber">将删除 ${mono(id)} 的图片引用、参数、提示、证据和复核记录。仅被此批次引用的原图也会清理，操作无法撤销。</div><p class="note">不影响导入前的文件、其他批次引用的图像或已导出的副本。若只想清空界面，请使用“复位本轮”。</p>`,
   button('close','取消')+button('confirmRemove','确认清理','bin','red',`data-id="${id}"`))
}
async function removeRun(id){
  await api(`/api/runs/${id}?confirm=${id}`,{method:'DELETE'})
  if(state.run?.id===id)clearView()
  closeDialog()
  await getHistory(true)
  toast('所选批次已从本机数据库清理')
}
function stageFiles(handles,source,note){
  releasePreview()
  const preview=handles.filter(f=>!f.name.toLowerCase().endsWith('.csv')).map(f=>{
    const image=URL.createObjectURL(f)
    return {image,thumb:image,name:f.name}
  })
  state.staged={files:handles,source,note,preview}
  state.run=null
  state.pos=0
  state.eventId=null
  state.timeline='all'
  state.latency=null
  $('error').hidden=true
  draw()
}
function uploadName(file){
  const path=file.webkitRelativePath
  return path?path.split('/').slice(1).join('/'):file.name
}
function openUpload(type,initial=[]){
  if(state.busy)return
  state.fileSet={type,files:initial}
  const seq=type!=='choose',append=type==='append'
  const title=append?'补充同组后图':seq?'导入同场景图片组':'换一张新图片'
  const html=`<div id="uploadBox" class="uploadbox">${icon('upload')}
     <p id="uploadCount">${seq?'拖入静态图片与一份 CSV':'拖入一张静态图片'}</p>
     <div class="group">${button('pick',seq?'选择图片与 CSV':'选择图片','picture','slim')}
     ${seq?button('directory','选择目录','folder','slim')+button('csv','另选清单','file','slim'):''}</div>
     <span class="tiny">JPG、PNG、BMP、WebP · 单张 ≤16 MB${seq?' · 每批 ≤80 张 / 96 MB':''}</span></div>
     <input id="pick" type="file" hidden accept=".jpg,.jpeg,.png,.webp,.bmp${seq?',.csv':''}" ${seq?'multiple':''}>
     <input id="directory" type="file" webkitdirectory multiple hidden>
     <input id="csv" type="file" hidden accept=".csv">
     ${seq?`<p class="note">清单需包含组号、帧号、相对路径、时间、点位编号和名称及时钟来源。请按采集时间排好行，保留原图序，不能复制或拼接。<a href="/api/template" download>下载模板</a></p>`:''}
     ${append?`<div class="callout">仅接续原点位和同一图片组。保留当前事件编号和已写入的复核结论。素材来源沿用 ${esc(sourceLabel[state.run?.source])}。</div>`:
       `<label class="field">图片来源<select id="source"><option value="">确认来源与许可后选择</option>
       <option value="synthetic">带标识的 AI 或程序合成图片</option><option value="public">许可明确的公开非监控图片</option><option value="consent">经拍摄对象同意的自摄图片</option></select></label>
       <label class="field">素材说明<input id="sourceNote" placeholder="公开图片请填写来源和许可，自摄图请勿写入身份" maxlength="240"></label>`}
      <label class="form-inline"><input id="allow" type="checkbox">本次输入不含真实监控图、视频或其截帧，已获准在本机私下复验。${seq?'已确认每个组号来自同一场景。':''}</label>`
  showDialog('upload',title,html,button('close','取消')+(append?'':button('stage','仅导入'))+
       button('upload-run',append?'补图并复核窗口':'导入并分析','play','primary'))
  function choose(files){
    state.fileSet.files=Array.from(files)
    showUploaded()
  }
  $('pick').onchange=ev=>choose(ev.target.files)
  $('directory').onchange=ev=>choose(ev.target.files)
  $('csv').onchange=ev=>choose([...state.fileSet.files.filter(f=>!f.name.toLowerCase().endsWith('.csv')),...ev.target.files])
  const box=$('uploadBox')
  box.ondragover=ev=>{ev.preventDefault();box.classList.add('drag')}
  box.ondragleave=()=>box.classList.remove('drag')
  box.ondrop=ev=>{ev.preventDefault();box.classList.remove('drag');choose(ev.dataTransfer.files)}
  showUploaded()
}
function showUploaded(){
  const files=state.fileSet.files
  if(!files.length)return
  const count=files.filter(f=>f.name.toLowerCase().endsWith('.csv')).length
  $('uploadCount').textContent=files.length===1?files[0].name:`已选 ${files.length-count} 张图片 · ${count} 份清单`
  if($('dialogError'))$('dialogError').hidden=true
}
async function pickAction(start){
  const started=performance.now()
  const {type,files}=state.fileSet
  if(!files.length)throw new Error('请先选择要导入的图片。')
  if(files.some(f=>!/\.(jpg|jpeg|png|webp|bmp|csv)$/i.test(f.name)))throw new Error('目录中含不支持的文件，请只选静态图片和 CSV。禁止导入视频。')
  const images=files.filter(f=>!f.name.toLowerCase().endsWith('.csv'))
  if(!images.length||images.length>80)throw new Error('每批请选择 1 至 80 张图片。')
  if(type==='choose'&&files.length!==1)throw new Error('单图入口请选择一张图片。')
  if(type!=='choose'&&files.length-images.length!==1)throw new Error('图组需一份 CSV 清单。可以用“另选清单”补充。')
  if(files.some(f=>!f.size||f.size>16*1024**2)||files.reduce((s,f)=>s+f.size,0)>96*1024**2)throw new Error('文件为空或超出允许的图片大小。')
  const source=$('source')?.value,note=$('sourceNote')?.value.trim()||''
  if(type!=='append'&&!source)throw new Error('请先选择合规的图片来源。')
  if(source==='public'&&!note)throw new Error('请记录公开图片的来源与许可。')
  if(!$('allow').checked)throw new Error('请先确认图片合规和使用范围。')
  closeDialog()
  if(type==='append'){await startRequest('append',files,started);return}
  stageFiles(files,source,note)
  if(start)await startRequest('infer',[],started)
}

async function progress(key){
  if(state.activeKey!==key)return
  try{
    const p=await api('/api/progress/'+encodeURIComponent(key))
    if(state.activeKey!==key)return
    $('progress').innerHTML=p.total?
       `${icon('chip')} <p>已保存 ${p.count} / ${p.total} 张　·　${p.events} 条提示与候选</p><progress value="${p.count}" max="${p.total}"></progress>`:
       `${icon('file')}<p>正在校验图片、顺序和权重</p>`
    if(p.status==='running'&&p.count&&p.events&&(state.run?.id!==p.id||state.run.count!==p.count)){
      const r=await api('/api/runs/'+p.id)
      if(state.activeKey===key&&r.frames.length)setRun(r,state.run?.id===p.id)
    }
  }catch{/* The primary request handles errors. */}
  if(state.activeKey===key)state.loader=setTimeout(()=>progress(key),245)
}
async function startRequest(mode,appended=[],started=performance.now()){
  if(state.busy)return
  if(mode==='infer'&&!state.staged)return
  if(mode!=='infer'&&!state.run)return
  closeDialog()
  const key=uid()
  const currentId=state.run?.id
  state.busy=true
  state.activeKey=key
  state.latency=null
  clearTimeout(state.timer)
  $('toast').hidden=true
  $('error').hidden=true
  $('progress').hidden=false
  $('progress').innerHTML=icon('chip')+`<p>${mode==='recompute'?'正在按原始输出复算规则':'正在执行本机分析'}</p>`
  updateActions()
  state.loader=setTimeout(()=>progress(key),180)
  const params={request_id:key,profile:state.profile,threshold:state.threshold,fight_threshold:state.fight}
  try{
    let r
    if(mode==='infer'||mode==='append'){
      const form=new FormData()
      const add=mode==='append'
      for(const file of (add?appended:state.staged.files))form.append('files',file,uploadName(file))
      const entries=add?{request_id:key}:{...params,source:state.staged.source,note:state.staged.note}
      for(const [k,v] of Object.entries(entries))form.append(k,String(v))
      r=await api(add?`/api/runs/${currentId}/append`:'/api/analyze',{method:'POST',body:form})
    }else{
      r=await api(`/api/runs/${currentId}/rerun`,jsonPost({...params,mode}))
    }
    state.activeKey=null
    clearTimeout(state.loader)
    releasePreview()
    $('progress').hidden=true
    setRun(r)
    const image=$('stage').querySelector('img')
    if(image)await image.decode().catch(()=>{})
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
    state.latency={id:r.id,ms:performance.now()-started}
    $('workspace').dataset.rendered=r.id
    $('workspace').dataset.elapsed=fmt(state.latency.ms,2)
    if($('elapsedValue'))$('elapsedValue').textContent='　·　操作到呈现 '+units(state.latency.ms)
    await getHistory()
    if(mode==='recompute')toast('已用原始输出复算规则，本次没有调用模型')
    else if(mode==='append')toast('后图已保存，证据仍关联原事件')
  }finally{
    clearTimeout(state.loader)
    state.busy=false
    state.activeKey=null
    $('progress').hidden=true
    updateActions()
  }
}
async function saveReview(id){
  const choice=document.querySelector('input[name=decision]:checked')
  if(!choice)throw new Error('请先选择人工复核结论。')
  const note=$('note').value
  $('saveReview').disabled=true
  try{
    const r=await api('/api/events/'+id+'/review',jsonPost({decision:choice.value,note,request_id:uid()}))
    closeDialog()
    setRun(r,true)
    await getHistory()
    toast(`复核已保存至本机 SQLite · ${id}`)
  }finally{if($('saveReview'))$('saveReview').disabled=false}
}
async function applySettings(recompute=false){
  state.profile=$('cfgProfile').value
  state.threshold=Number($('threshold').value)
  state.fight=Number($('fight').value)/100
  closeDialog()
  draw()
  if(recompute){await startRequest('recompute');return}
  await refreshHealth(state.profile)
  if(state.model.ready)toast('参数已应用到下次分析，历史判据保持原快照')
}
async function action(node){
  const a=node.dataset.act,id=node.dataset.id
  if(node.disabled)return
  switch(a){
    case 'choose':case 'group':case 'append':openUpload(a);break
    case 'pick':case 'directory':case 'csv':$(a).click();break
    case 'stage':await pickAction(false);break
    case 'upload-run':await pickAction(true);break
    case 'analyze':await startRequest('infer');break
    case 'force':await startRequest('force');break
    case 'reset':clearView();toast('本轮界面已复位，原图和历史记录保留');break
    case 'settings':openSettings();break
    case 'defaults':$('cfgProfile').value=state.defaultProfile||'fusion';$('threshold').value=68;$('fight').value=30;$('threshold').dispatchEvent(new Event('input'));break
    case 'applySettings':await applySettings();break
    case 'recompute':await applySettings(true);break
    case 'history':await getHistory(true);break
    case 'work':closeDialog();switchPanel('work');break
    case 'load':await loadRun(id,node.dataset.eid);break
    case 'remove':openRemove(id);break
    case 'confirmRemove':await removeRun(id);break
    case 'review':openReview(id||state.eventId);break
    case 'save-review':await saveReview(id);break
    case 'refs':openDetails('refs');break
    case 'details':openDetails();break
    case 'detail-tab':openDetails(node.dataset.tab);break
    case 'export':openExport();break
    case 'event':focusEvent(id);$('stage').scrollIntoView({block:'nearest'});break
    case 'frame':navigate(Number(node.dataset.pos));break
    case 'prev':navigate(state.pos-1);break
    case 'next':navigate(state.pos+1);break
    case 'zoom':openZoom();break
    case 'inspect-zoom':state.zoomOverlay=!state.zoomOverlay;openZoom();break
    case 'actual':
      if(state.zoomOverlay){state.zoomOverlay=false;openZoom()}
      $('zoomStage').classList.toggle('actual')
      break
    case 'locate':case 'window':focusEvent(state.eventId);if(state.dialog==='zoom')openZoom();break
    case 'all':state.timeline='all';drawStrip();break
    case 'close':closeDialog();break
    case 'help':openGuide();break
    case 'retry-model':await refreshHealth(state.profile);if(state.dialog==='settings')openSettings();break
    case 'dismiss':$('error').hidden=true;break
    case 'privacy':
      closeDialog()
      state.privacy=!state.privacy
      $('privacy').hidden=!state.privacy
      $('mast').inert=state.privacy
      document.querySelector('main').inert=state.privacy
      if(state.privacy)$('privacy').querySelector('button').focus()
      break
  }
}
let recentThumb=null
document.addEventListener('click',ev=>{
  const node=ev.target.closest('[data-act]')
  if(!node)return
  if(node.dataset.act==='frame'&&node.classList.contains('tile')&&ev.detail){
    const now=performance.now()
    if(recentThumb?.idx===node.dataset.pos&&now-recentThumb.at<450){
      recentThumb=null
      navigate(Number(node.dataset.pos))
      openZoom()
      return
    }
    recentThumb={idx:node.dataset.pos,at:now}
  }else recentThumb=null
  action(node).catch(fail)
})
$('dialog').addEventListener('cancel',ev=>{ev.preventDefault();closeDialog()})
$('dialog').addEventListener('click',ev=>{
  if(ev.target!==$('dialog'))return
  const b=ev.target.getBoundingClientRect()
  if(ev.clientX<b.left||ev.clientX>b.right||ev.clientY<b.top||ev.clientY>b.bottom)closeDialog()
})
document.addEventListener('keydown',ev=>{
  if(state.privacy||state.panel!=='work'||ev.altKey||ev.metaKey||ev.ctrlKey||ev.target.matches('input,textarea,select'))return
  if(state.dialog&&!['zoom','details'].includes(state.dialog))return
  if(ev.key==='ArrowLeft'||ev.key==='ArrowRight'){
    ev.preventDefault();navigate(state.pos+(ev.key==='ArrowRight'?1:-1))
  }
})
for(const key of ['boxes','bones','area'])$(key).onchange=drawStage
$('stage').ondragover=ev=>{ev.preventDefault();if(!state.busy)$('stage').classList.add('drag')}
$('stage').ondragleave=()=>$('stage').classList.remove('drag')
$('stage').ondrop=ev=>{
  ev.preventDefault()
  $('stage').classList.remove('drag')
  const files=Array.from(ev.dataTransfer.files)
  if(files.length)openUpload(files.length===1?'choose':'group',files)
}
window.addEventListener('dragover',e=>e.preventDefault())
window.addEventListener('drop',e=>e.preventDefault())
let searchTimer
$('search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>getHistory().catch(fail),180)}
$('filter').onchange=()=>getHistory().catch(fail)
qsa('[data-icon]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)))
draw()
refreshHealth().then(h=>state.defaultProfile=h.profile).catch(fail)
getHistory().catch(fail)
