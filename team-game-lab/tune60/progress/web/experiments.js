// Read-only experiment view. No gameplay requests or account identifiers.
(() => {
  const by = id => document.getElementById(id)
  const modal = by('mcLab'), nav = modal.querySelector('nav'), slider = by('labRange')
  const pic = modal.querySelector('img')
  const text = (id, v) => { by(id).textContent = v ?? '' }
  const base = '/mc-runs/'
  const stamp = t => t ? new Date(t*1000).toLocaleString('zh-CN', {hour12:false}) : '—'
  const elapsed = s => [Math.floor(s/3600),Math.floor(s/60)%60,Math.floor(s)%60].map(n => String(n).padStart(2,'0')).join(':')
  const inventory = o => Object.entries(o || {}).map(([k,n]) => k+' ×'+n).join('、')
  let key, current, history=[], follow=true, revision='', timer, request, serial=0
  const memoryInfo=document.createElement('p')
  memoryInfo.id='labEvidence'
  const preview=by('labState').querySelector('pre')
  preview.before(memoryInfo)
  function showImage(frame, label) {
    let src=''
    if (frame && /^(?:latest|[a-f0-9]{64})\.png$/.test(frame.name))
      src=base+current.id+'/'+frame.name+'?t='+frame.ts
    const old=follow && current.status==='运行中' && frame && Date.now()/1000-frame.ts>60
    text('labCaption',src ? label+' · '+stamp(frame.ts)+(old?' · 已超过 1 分钟未采样':'') : '此处仅有文字记录')
    if (src && src===pic.getAttribute('src')) return
    pic.hidden=true
    pic.removeAttribute('src')
    text('labEmpty',src?'正在读取截图…':follow?'该实验未保存原图，可查看决策轨迹':'本轮没有关联截图')
    if (!src) return
    pic.onload=()=>{ if (pic.getAttribute('src')===src) { pic.hidden=false; text('labEmpty','') } }
    pic.onerror=()=>{ if (pic.getAttribute('src')===src) { pic.removeAttribute('src'); text('labEmpty','截图暂不可用') } }
    pic.src=src
  }
  function drawTurn() {
    slider.max=Math.max(0,history.length-1)
    if (follow) slider.value=slider.max
    const row=history[Number(slider.value)]
    by('labScrub').hidden=!row
    showImage(follow?current.frame:row?.frame,follow?'最近采样画面':'本轮最后一张操作前截图')
    if (!row) return
    by('labLatest').disabled=follow
    text('labIndex',(follow?'最新记录':'回看')+' · 第 '+row.i+' 轮 · '+elapsed(row.t))
    text('labCommand',row.cmd)
    const pos=row.pos && ['x','y','z'].map(k=>Number(row.pos[k]).toFixed(1)).join(' / ')
    const result={executed:row.ok?'回执成功':'未通过验收',stale:'结果过期',invalid:'无效决策'}[row.status]||row.status
    text('labResult',[result,row.detail,pos && 'XYZ '+pos].filter(Boolean).join(' · '))
    text('labGoal',row.goal && '当时目标　'+row.goal)
  }
  slider.oninput=()=>{follow=false;drawTurn()}
  by('labLatest').onclick=()=>{follow=true;drawTurn()}
  function render(d) {
    current=d
    by('labContent').hidden=false
    const stale=d.status==='运行中' && Date.now()/1000-d.ts>120
    const mode=stale?'更新超时':d.status
    text('labStatus',mode)
    by('labStatus').dataset.mode=mode
    text('labModel',d.model)
    text('labTime','进度更新于 '+stamp(d.ts))
    text('labReason',d.reason || (stale?'最近两分钟没有新进度。':''))
    text('labProgress',d.fixed ? '固定白天 · 已运行 '+elapsed(d.span/20)+' / '+elapsed(d.target/20) :
         '自然昼夜 · '+(d.span/24000).toFixed(2)+' / '+d.target/24000+' 个昼夜')
    modal.querySelector('progress').value=Math.min(1,d.span/d.target)
    text('labVitals','生命 '+(d.hp??'—')+'　饥饿 '+(d.food??'—')+'　死亡 '+(d.life??'—')+' 次')
    text('labCoverage',d.rounds+' 轮决策 · '+d.count+' 条视觉记录 · '+d.linked+' 条关联原图'+(d.unique?'（去重 '+d.unique+' 张）':''))
    text('labInventory',(inventory(d.stock)||'暂无记录')+'　穿戴 '+(Object.keys(d.gear||{}).length?JSON.stringify(d.gear):'无记录'))
    by('labState').hidden=!d.state
    if (d.state) {
      const info=d.stateMode==='read'?'用于续接规划':'本轮仅记录'
      const ach=(d.state.milestones||[]).map(m=>'第 '+m.step+' 轮 '+m.item)
      memoryInfo.textContent=ach.length?'已核实的进展　'+ach.join('、'):'尚无物品变化与成功回执同时确认的进展。'
      by('labState').querySelector('summary').textContent='模型进度 · state.json　'+info+' · 第 '+d.state.step+' 轮'
    }
    const json=d.state?JSON.stringify(d.state,null,2):''
    if (preview.textContent!==json) preview.textContent=json
    drawTurn()
  }
  async function load(url,signal) {
    const res=await fetch(base+url,{signal,cache:'no-store'})
    if (!res.ok) throw Error()
    return res.json()
  }
  async function refresh() {
    clearTimeout(timer)
    request?.abort()
    const id=++serial
    request=new AbortController()
    const signal=request.signal
    const controller=request
    const timeout=setTimeout(()=>controller.abort(),6000)
    try {
      const runs=await load('index.json',signal)
      if (id!==serial) return
      const newest=items=>items.reduce((a,b)=>a && a.ts>b.ts?a:b,null)
      const d=runs.find(r=>r.id===key) || newest(runs.filter(r=>r.status==='运行中' && Date.now()/1000-r.ts<120)) || newest(runs)
      if (!d) throw Error()
      key=d.id
      if (nav.dataset.keys!==JSON.stringify(runs.map(r=>[r.id,r.title]))) {
        nav.dataset.keys=JSON.stringify(runs.map(r=>[r.id,r.title]))
        nav.replaceChildren(...runs.map(r=>{
          const b=document.createElement('button')
          b.textContent=r.title
          b.dataset.key=r.id
          b.onclick=()=>{
            if (key===r.id) return
            key=r.id
            follow=true
            by('labContent').hidden=true
            text('labError','正在读取实验…')
            refresh()
          }
          return b
        }))
      }
      for (const b of nav.children) b.setAttribute('aria-pressed',String(b.dataset.key===key))
      if (!d.revision || !/^[a-z0-9-]+$/.test(key)) {
        by('labContent').hidden=true
        text('labError',d.status)
        return
      }
      const rev=key+'/'+d.revision
      if (rev!==revision) {
        const rows=await load(key+'/turns.json',signal)
        if (id!==serial) return
        history=rows
        revision=rev
      }
      text('labError','')
      render(d)
    } catch {
      if (id===serial) {
        text('labError','暂时无法读取实验，正在重新连接。')
        text('labStatus','更新中断')
        by('labStatus').dataset.mode=''
      }
    } finally {
      clearTimeout(timeout)
      if (id===serial && modal.open) timer=setTimeout(refresh,document.hidden?20000:5000)
    }
  }
  function open() {
    if (!modal.open) {by('labContent').hidden=true;modal.showModal()}
    follow=true
    refresh()
  }
  by('showExperiments').onclick=open
  by('showRunDetails').onclick=open
  modal.addEventListener('close',()=>{ ++serial; clearTimeout(timer); request?.abort() })
  function route() {
    const match=location.hash.match(/^#mc-latest(?:\/([a-z0-9-]+))?$/)
    if (match) {key=match[1];open()}
  }
  window.addEventListener('hashchange',route)
  route()
})()
