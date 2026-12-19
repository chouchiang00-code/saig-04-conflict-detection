'use strict'
function showDialog(type,title,body,foot='',extra=''){
  $('toast').hidden=true
  const d=$('dialog')
  state.dialog=type
  d.className=extra
  d.innerHTML=`<div class="dialog-head"><h2 id="dialogTitle">${esc(title)}</h2>${ibtn('close','关闭','close')}</div>${type==='zoom'?body:`<div class="dialog-body">${body}<div id="dialogError" class="alertbox" role="alert" hidden></div></div>`}${foot?`<div class="dialog-foot">${foot}</div>`:''}`
  if(!d.open)d.showModal()
  updateActions()
}
function closeDialog(){
  state.zoomOverlay=false
  if($('dialog').open)$('dialog').close()
  state.dialog=''
  $('dialog').innerHTML=''
}
function rows(values){
  return `<dl class="info-list">${values.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join('')}</dl>`
}
function modelCards(m){
  if(!m)return ''
  const flags=m.names?`<div class="callout">读取模型元数据 · ${esc(Object.entries(m.names).map(([k,v])=>k+' '+v).join(' / '))}。本题只使用名称为 fight 的检测输出。</div>`:''
  return flags+(m.models||[]).map(x=>`<div class="model-card"><div class="between"><b>${esc(x.model)}</b>${badge(x.input,'blue')}</div>
     <p class="subtle">${esc(x.file)} ${x.license?' · '+esc(x.license):''}</p><code>SHA-256 · ${esc(x.sha256)}</code></div>`).join('')
}
function openSettings(){
  const m=state.model
  const choices=Object.entries(state.profiles).map(([id,name])=>`<option value="${esc(id)}" ${state.profile===id?'selected':''}>${esc(name)}</option>`).join('')
  const body=`<div id="settingsInfo">${m?.ready?`<div class="callout blue">${icon('chip')} 本机 CPU · ONNX Runtime ${esc(m.ort)} · 模型载入 ${units(m.load_ms)}</div>`:`<div class="alertbox">${esc(m?.error||'等待载入本机模型')}</div>`}</div>
    <label class="field">新推理采用的模型<select id="cfgProfile">${choices}</select></label>
    <p class="form-help" id="cfgHint"></p>
    <div class="settings-row" id="ruleBlock"><div class="between"><label for="threshold">动作规则阈值</label><strong class="code mint" id="cfgRule">${state.threshold}</strong></div>
    <input type="range" min="50" max="95" step="1" id="threshold" value="${state.threshold}"><div class="between tiny"><span>50 · 更灵敏</span><span>95 · 更保守</span></div></div>
    <div class="settings-row" id="fightBlock"><div class="between"><label for="fight">YOLO26m · fight 置信度阈值</label><strong class="code mint" id="cfgFight">${fmt(state.fight,2)}</strong></div>
    <input type="range" min="5" max="95" step="1" id="fight" value="${Math.round(state.fight*100)}">
    <p class="form-help">模型分值须严格超过阈值。候选归档下限 0.01，低于下限只保留峰值。</p></div>
    <div class="callout">规则评分由几何、语义与相邻动作证据合成，取值 0–100，不代表冲突概率。调参复算只重放已保存的视觉输出，切换模型需重新推理。</div>
    <div class="between"><h3>已加载模型与校验值</h3><button class="text-action" data-act="retry-model">重新检查 ${icon('refresh')}</button></div>
    ${modelCards(m)}<p class="note">模型权重保存在本机 models 目录。标签、原图坐标及每次调用耗时可在“本次推理”查看。</p>`
  showDialog('settings','模型与参数',body,button('defaults','恢复默认','','textbtn')+
    button('recompute','按原始输出复算','refresh','','id="recompute"')+button('applySettings','应用到下次分析','','primary','data-stop'),'drawer')
  function update(){
    const p=$('cfgProfile').value
    $('cfgHint').textContent=({fusion:'YOLO26m 检测与人体姿态交叉核对，近距双人区域再调用 SigLIP 2 辅助排除正常互动。',pose:'YOLOX-S 人体检测，RTMPose 肩髋和四肢估计，SigLIP 2 近距动作语义与图组时序规则。',shared:'单独评估 YOLO26m 的 fight 类定位。此模式不使用姿态，也不生成规则评分。'})[p]
    $('ruleBlock').hidden=p==='shared'
    $('fightBlock').hidden=p==='pose'
    $('cfgRule').textContent=$('threshold').value
    $('cfgFight').textContent=fmt($('fight').value/100,2)
    $('recompute').disabled=state.busy||!state.run||state.run.status!=='done'||state.run.snapshot.profile!==p
  }
  for(const name of ['cfgProfile','threshold','fight'])$(name).addEventListener('input',update)
  update()
}
function evidenceTable(r,e){
  if(!e||e.kind==='candidate')return '<p class="note">当前没有同组连续事件。单图不会填充证据窗口。</p>'
  const rows=e.slots.map((i,j)=>{
    const f=r.frames[i],delta=j-5
    const d=delta===0?'触发':(delta>0?'+':'')+delta
    if(i==null)return `<tr><td>${d}</td><td colspan="4" class="subtle">${delta>0?'同组后图缺失或尚未到达':'同组前图不足'}</td></tr>`
    return `<tr data-index="${i}" data-act="frame" data-pos="${i}" class="${state.pos===i?'highlight':''}">
    <td>${d}</td><td>#${f.frame_id}</td><td>${esc(f.sequence_id)}</td><td>${esc(f.captured_at)}</td><td>${esc(f.name)}</td></tr>`
  }).join('')
  return `<div class="table-scroll"><table class="dense"><thead><tr><th>偏移</th><th>帧号</th><th>组别</th><th>时间</th><th>原图</th></tr></thead><tbody>${rows}</tbody></table></div>`
}
function openDetails(tab='chain'){
  const r=state.run,f=current(),e=selectedEvent()
  if(!f)return
  const v=f.vision,d=f.decision,b=d.best,t=f.timing,m=r.snapshot.vision
  state.detailsTab=tab
  const tabs=[['chain','本次推理'],['raw','模型输出'],['times','逐图耗时'],['refs','证据明细']]
  let body=`<div class="tabs">${tabs.map(([k,label])=>`<button data-act="detail-tab" data-tab="${k}" class="${k===tab?'selected':''}">${label}</button>`).join('')}</div>`
  if(tab==='chain'){
    body+=`<div class="callout ${t.new_inference?'blue':'amber'}">${t.new_inference?'本图已新执行本地模型推理。未使用历史结果缓存。':'规则复算 · 沿用 '+esc(r.parent_id)+' 的视觉输出，本次没有调用视觉模型。'}</div>
      ${rows([['请求编号',mono(f.request_id)],['分析批次',mono(r.id)+' · '+modeLabel[r.mode]],['模型组合',esc(cfgLabel[r.snapshot.profile])],
       ['文件',esc(f.name)+' · '+f.width+' × '+f.height],['组别和点位',esc(f.sequence_id)+' / '+esc(f.site_name)+' / '+esc(f.site_id)],
       ['采集顺序',mono('#'+f.frame_id)+' · '+esc(f.captured_at||'无时基')+' · '+esc(f.time_source)],
       ['素材来源',esc(sourceLabel[r.source])+' · '+esc(r.note||'本机私下复验')],
       ['生效阈值',esc([r.snapshot.profile!=='shared'?'规则 ≥ '+r.threshold:'',v.fight?'fight > '+fmt(r.snapshot.fight_threshold,2):'',v.profile!=='shared'?'人体 ≥ '+m.detector_threshold+' / 关节 ≥ '+m.point_threshold:''].filter(Boolean).join(' · '))],
       ['状态变化',esc(f.boundary||'同组相邻图片')+' → '+esc(verdictLabels[d.status][0])],
       ['事件编号',f.event_ids.length?mono(f.event_ids.join(' / ')):'无新增关联'],
       ['运行设备',mono(m.device)+' · ORT '+esc(m.ort)],['加载时间',units(m.load_ms)+'（会话首次初始化）']])}
      <h3>动作与排除依据</h3>${listReasons(d.reasons)}`
    if(v.fight)body+=`<h3>YOLO26m 实际输出</h3>${rows([['类别','fight · '+esc(v.fight.count_target)+' / '+esc(v.fight.count_returned)+' 项'],['峰值',mono(fmt(v.fight.peak,7))+' · 阈值 '+fmt(r.snapshot.fight_threshold,2)],['有效框',String(v.fight.candidates.filter(c=>c.score>r.snapshot.fight_threshold).length)+' 个']])}`
    if(b&&Object.keys(b.parts).length)body+=`<h3>规则评分组成 · ${d.score} 分</h3><p class="note">${esc(Object.entries(b.parts).map(([k,n])=>k+' '+n).join('　'))}</p>
      <p class="form-help">各项相加后四舍五入，最高 100 分。出现明确排除条件时，分数最高 44 分。</p>`
    if(r.warnings.length)body+=`<h3>关联重置记录</h3>${listReasons(r.warnings)}`
    const files=[
      'server.py · analyze → engine.py · Engine.analyze',
      'ingest.py · prepare → pipeline.py · Models.infer',
      v.fight?'shared_yolo.py · SharedDetector.infer · fight':'',
      v.profile!=='shared'?'vision.py · Vision.detect → keypoints → classify':'',
      'rules.py · decide → EventAssembler.add',
      'store.py · Store.save_frame → Store.review'
    ].filter(Boolean)
    body+=`<h3>实际调用链</h3><pre>${esc(t.new_inference?files.join('\n'):'engine.py · Engine.analyze → store.py · Store.raw_inputs\nrules.py · decide → EventAssembler.add\nstore.py · Store.save_frame')}</pre>
    <h3>模型文件与校验</h3>${modelCards(m)}`
  }else if(tab==='raw'){
    body+=`<div class="callout">候选框使用原图像素坐标。人体检测分、动作文字相似度和规则评分分开记录，没有身份特征。</div>`
    if(v.fight)body+=`<h3>fight 类检测与原始坐标</h3><pre>${esc(JSON.stringify(v.fight,null,2))}</pre>`
    if(v.profile!=='shared'){
      body+=`<h3>人体检测 · YOLOX-S</h3>${rows([['原始候选',v.raw.anchors+' → 超阈 '+v.raw.passed+' → 抑制后 '+v.raw.nms],['实际使用',v.people.length+' 人 · 最高分 '+fmt(v.raw.peak,4)],['两两组合',d.pair_count+' 对']])}`
      v.people.forEach((p,i)=>body+=`<details><summary>#${pad(i+1)} 人体 · ${fmt(p.score*100,1)}% · 有效关节 ${p.valid}/12</summary><p class="note">肩、肘、腕、髋、膝、踝，各按左右排列。每行包含 x、y、关键点响应值。</p><pre>${esc(JSON.stringify(p,null,2))}</pre></details>`)
      body+=`<h3>交互区域与语义</h3><p class="note">区域内图像与 10 类动作描述的余弦相似度，仅作辅助。没有近距双人候选时跳过语义编码。</p>
        <pre>${esc(JSON.stringify(v.regions,null,2))}</pre><h3>位置与动作特征</h3><pre>${esc(JSON.stringify(b?.features||{},null,2))}</pre>`
    }
  }else if(tab==='times'){
    const ms=f.vision.ms
    body+=`<div class="callout blue">${t.new_inference?'全批处理 '+units(r.total_ms)+' · 证据组织及写库 '+units(r.evidence_ms):'本轮仅复算规则，模型分段耗时记为零。'}</div>
      <div class="measurement-grid">${[
        ['YOLO26m',t.new_inference&&ms.shared?units(ms.shared):'未调用'],
        ['YOLOX-S',t.new_inference&&ms.detector?units(ms.detector):'未调用'],
        ['RTMPose-m',t.new_inference&&ms.pose?units(ms.pose):'未调用'],
        ['SigLIP 2',t.new_inference&&ms.semantics?units(ms.semantics):'未调用'],
        ['视觉实际用时',units(t.vision)],['规则及窗口',fmt(t.rules+t.window,2)+' ms'],
        ['当前处理',units(t.processing)],['首条提示',r.first_prompt_ms==null?'未触发':units(r.first_prompt_ms)],
        ['操作到呈现',state.latency?.id===r.id?units(state.latency.ms):'历史查询不计时']
      ].map(([k,v])=>`<div><label>${esc(k)}</label><b>${esc(v)}</b></div>`).join('')}</div>
      <p class="note">批次准备 ${units(r.preflight_ms)}，本图输入校验 ${fmt(t.validation,2)} ms。</p>
      <p class="note">联合模式在 CPU 上并行运行检测与姿态分支，分段时间有重叠。单图处理含校验、解码、视觉、规则和缩略图，不含数据库写入。整批计时包含写入。</p>
      ${e?reviewLedger(e):''}
      <h3>逐图处理记录</h3>
      <div class="table-scroll"><table class="dense"><thead><tr><th>帧号</th><th>视觉 ms</th><th>规则 ms</th><th>处理 ms</th><th>结果</th></tr></thead><tbody>
      ${r.frames.map(x=>`<tr data-act="frame" data-index="${x.idx}" data-pos="${x.idx}" class="${x.idx===state.pos?'highlight':''}"><td>#${pad(x.frame_id)}</td><td>${fmt(x.timing.vision,1)}</td><td>${fmt(x.timing.rules,2)}</td><td>${fmt(x.timing.processing,1)}</td><td>${verdictLabels[x.decision.status][0]}</td></tr>`).join('')}</tbody></table></div>`
  }else{
    body+=`<h3>${e?e.id:'未关联事件'}</h3>${e?badge(e.evidence_status,e.complete?'mint':'amber'):''}
       <p class="note">前后图严格来自同组、同点位和连续时间段。点击行切换当前图。</p>
       ${evidenceTable(r,e)}<h3>当前原图 SHA-256</h3><pre>${esc(f.sha)}</pre>
       <p class="note">当前时间 ${esc(f.captured_at||'未知')} · ${esc(f.time_source)} · ${esc(f.site_name)}。</p>
       ${button('zoom','查看原图','enlarge')} ${e?reviewLedger(e):''}`
  }
  showDialog('details',`${r.mode==='recompute'?'规则复算':'推理记录'} · 图像 #${pad(f.frame_id)}`,body,`<div class="grow tiny">本机留存 · ${esc(r.id)}</div>${button('export','导出结果','download','','data-stop')}${e?button('review','人工复核','edit','primary',`data-id="${e.id}" data-stop`):''}`,'drawer')
}
function reviewLedger(e){
  return `<h3>人工复核记录　${mono(e.id)}</h3>${e.reviews.length?e.reviews.map(r=>`<div class="model-card"><div class="between">${badge(r.decision,'mint')}<span class="tiny">${esc(stamp(r.created))}</span></div><p class="note">${esc(r.note||'未填写备注')}</p></div>`).join(''):'<p class="note">尚未复核。模型不会自动写入人工结论。</p>'}`
}
function openReview(id){
  const e=state.run?.events.find(e=>e.id===id)
  if(!e)return
  focusEvent(id)
  const f=current()
  const body=`<div class="review-layout"><div><div class="review-img">${imageFigure(f)}</div>
    ${rows([['事件编号',mono(e.id)],['证据状态',esc(e.evidence_status)],['当前图片',esc(f.name)],['位置',esc(f.site_name)]])}</div><div>
    <div class="callout amber">请核对原图和前后互动。判断仅在本机留存，不触发报警或处置。</div>
    <h3>人工结论</h3><div class="review-choices">${['需关注','误报','无法判断'].map(c=>`<label><input name="decision" type="radio" value="${c}" ${e.review?.decision===c?'checked':''}>${c}</label>`).join('')}</div>
    <label class="field">复核备注<textarea id="note" rows="3" maxlength="400" placeholder="可记录排除原因或仍需核实的动作，勿写个人身份信息">${esc(e.review?.note||'')}</textarea></label>
    ${reviewLedger(e)}</div></div>`
  showDialog('review',`人工复核 · ${eventKind(e)}`,body,button('refs','核对证据','list','textbtn')+button('close','取消')+button('save-review','保存复核','check','primary',`data-id="${e.id}" id="saveReview"`),'large')
}
function openZoom(){
  const f=stageFrame()
  if(!f)return
  const inspect=state.zoomOverlay&&f.vision
  const label=`${inspect?'判据叠加':'原图'} · ${f.name}`
  const info=`${f.sequence_id||'预览'}　#${f.frame_id??state.pos+1}　${f.captured_at||''}　${f.time_source||''}`
  const marks=inspect?boxDrawing(f)+`<aside class="inspect-note"><b class="${f.decision.hit?'amber':'mint'}">${esc(verdictLabels[f.decision.status][0])}</b>
    <p>${esc(sourceLabel[state.run.source])} · ${esc(cfgLabel[f.vision.profile])}</p>
    <p>${f.vision.profile==='shared'?'fight 峰值 '+fmt(f.vision.fight.peak,4):'规则评分 '+fmt(f.decision.score)+' / 100　阈值 '+state.run.threshold}</p>
    ${listReasons(f.decision.reasons.filter(x=>!x.startsWith('单图只能')).slice(0,3))}
    <p>提示仅供人工复核</p></aside>`:''
  showDialog('zoom',label,`<div class="zoom-stage" id="zoomStage"><img class="photo" data-act="actual" src="${esc(f.image)}" alt="${esc(f.name)}">${marks}</div>
   <div class="zoom-bar">${ibtn('prev','上一张','left',state.pos===0)}${mono(info)}${ibtn('next','下一张','right',state.pos===activeFrames().length-1)}
   ${f.vision?button('inspect-zoom',inspect?'隐藏判据':'显示判据','eye',inspect?'slim tint':'slim'):''}
   ${button('actual','原始尺寸','enlarge','slim') }${selectedEvent()?button('locate','触发图','target','slim'):''}</div>`,'','full')
}
function openExport(){
  const r=state.run
  if(!r)return
  showDialog('export','导出分析结果',`<div class="callout">仅导出当前批次 ${mono(r.id)} 的本机分析结果与复核记录，不包含原图文件。请妥善保管导出件。</div>
  <h3>逐图表格</h3><p class="note">CSV 包括图片序号、时间、依据、触发点、前后图数量、耗时和人工结论。</p>
  <a class="btn block" data-format="csv" href="/api/runs/${r.id}/export?format=csv" download>${icon('download')} 下载 CSV</a>
  <h3>结构化明细</h3><p class="note">JSON 附参数快照、原始模型输出、同组证据引用和全部复核版本。</p>
  <a class="btn block" data-format="json" href="/api/runs/${r.id}/export?format=json" download>${icon('download')} 下载 JSON</a>`)
}
function openGuide(){
  showDialog('help','操作指南与使用边界',`<div class="callout amber">仅处理许可明确的公开非监控图片、带标识的合成图片或经本人同意的自摄图片。禁止真实监控图、视频截帧、视频和摄像头。</div>
    <h3>更换新图片</h3><p class="note">选择“换图”，确认来源，导入静态图片。单图只给姿态候选，不会拼接证据。导入后可用“强制重新推理”核对最新的请求编号和耗时。</p>
    <h3>核对同一组的前后图片</h3><p class="note">选择“导入图组”，同时导入图片与 UTF-8 的 CSV 清单。以清单逐行指定的组别、帧号、点位和采集时间为准。时间需含时区，模拟秒需标明“模拟时钟”。遇到跳帧、换组、换点位、间隔超过 2 秒或明显切景时切断关联。</p>
    <a class="btn" href="/api/template" download>${icon('download')} 下载 CSV 模板</a>
    <h3>处理提示</h3><p class="note">点击缩略图查看，双击放大原图。方向键切换前后图。橙色标记触发图与疑似交互区域，绿色和蓝色骨架代表当前图片内不同人体，不跨组跟踪。</p>
    <h3>保存与清理</h3><p class="note">选择“人工复核”写入本机 SQLite。“复位本轮”仅清空当前界面。通过“复核记录”按批次清理证据，仍被其他批次引用的原图会保留。</p>
    <p class="note">本机断网运行。每张 ≤16 MB，每批 ≤80 张且不超过 96 MB。“盾牌”可临时遮挡工作台。</p>
    <p class="tiny">模型来源与许可见 README 和 licenses 目录。程序不会自动下载任何素材。</p>`)
}
