// Keep each game's row and its controls stable while the status feed updates.
window.backgroundPanel = function(root) {
  const make = (tag, text='', cls='') => {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = cls;
    return el;
  };
  const button = (text, action) => {
    const b = make('button',text);
    b.type = 'button';
    b.dataset.action = action;
    return b;
  };
  const states = {resource:'等待资源',running:'运行', waiting:'等待', paused:'暂停', pausing:'将暂停',
    stopping:'停止中', stopped:'已停', failed:'异常',starting:'连接中',live:'监控',
    stale:'超时',error:'异常',off:'待机'};
  const statusNames = {afk:'AFK Check',offline:'断线',lost:'连接丢失',lobby:'大厅',playing:'游戏中',unknown:'待确认'};
  const top = make('div','','bg-top');
  const count = make('b');
  const stopAll = button('全部停止','stopAll');
  top.append(make('strong','并行挂机'),count,stopAll);
  const list = make('div','','bg-list');
  const error = make('div','','bg-error');
  error.setAttribute('role','alert');
  root.append(top,list,error,make('small','展开游戏查看角色 · 各游戏独立规划，同一游戏共享 Qwen，每人独立 Lumine2'));
  const rows = new Map();
  let pending = null;
  function create(game) {
    const florr = game.id==='florr';
    const el = make('div','','bg-game');
    el.dataset.game = game.id;
    const head = make('div','','bg-line');
    const details = make('div','','bg-details');
    const name = button(game.name,'expand');
    name.className = 'bg-name';
    name.setAttribute('aria-expanded','false');
    details.hidden = true;
    const roles = make('select');
    roles.setAttribute('aria-label',game.name+' 角色数');
    for(let n=florr?2:1;n<=6;n++) roles.add(new Option(n+' 人',n));
    const badge = make('span','','bg-badge');
    const actions = make('div','','bg-actions');
    const alert = make('div','','bg-error');
    head.append(name,roles,badge,actions);
    el.append(head,alert,details);
    list.append(el);
    const row = {el,details,roles,name,badge,actions,alert};
    rows.set(game.id,row);
    return row;
  }
  root.addEventListener('click',async e=>{
    const btn=e.target.closest('button');
    if(!btn || btn.disabled) return;
    if(pending && !(pending.mcStarting && btn===stopAll)) return;
    const game=btn.closest('[data-game]')?.dataset.game;
    const row=rows.get(game);
    const {action,id}=btn.dataset;
    if(action==='expand'){
      row.details.hidden=!row.details.hidden;
      btn.setAttribute('aria-expanded',String(!row.details.hidden));
      return;
    }
    // Server startup may take over a minute. Keep Stop All available and
    // ignore the original response if a cancellation has superseded it.
    const request={mcStarting:game==='minecraft' && ['retry','start'].includes(action)};
    pending=request;
    if(request.mcStarting) {
      stopAll.disabled=false;
      row.badge.textContent=states.starting;
    }
    btn.disabled=true;
    error.textContent='';
    try {
      const r=await fetch('/api/background',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action,game,id,roles:row ? Number(row.roles.value) : undefined})});
      const result=await r.json();
      if(pending===request && !result.ok) error.textContent=result.error || '操作失败';
    } catch {
      if(pending===request) error.textContent='连接中断，请检查本地服务';
    } finally {
      if(pending===request) pending=null;
      btn.disabled=false;
    }
  });
  function controls(row,options,id){
    const key=JSON.stringify([options,id]);
    if(key===row.key) return;
    row.key=key;
    row.actions.replaceChildren(...options.map(([text,action,disabled])=>{
      const b=button(text,action);
      if(id) b.dataset.id=id;
      b.disabled=!!disabled;
      b.setAttribute('aria-label',row.name.textContent+' '+text);
      if(['start','huntFlorr'].includes(action)) {
        b.className='bg-start';
        b.title='多人挂机时，游戏画面将发送到已配置的 Qwen 服务';
      }
      return b;
    }));
  }
  const activity=new Map();
  function showFlorr(row,f,watching) {
    const active=f.hunting;
    const mode=f.mode||'off';
    const afk=Object.keys(f.states||{}).filter(k=>f.states[k]==='afk');
    const offline=Object.keys(f.states||{}).filter(k=>['lost','offline'].includes(f.states[k]));
    const idle=[];
    if(!active) activity.clear();
    if(active && mode==='live') for(const [k,p] of Object.entries(f.players||{})) {
      const prev=activity.get(k);
      const tick=[f.started,f.states[k],p.moves,p.attacks].join('/');
      if(!prev || prev.tick!==tick || p.calls<prev.calls || !p.dialog ||
          !/模型未输出输入|推理异常|未获允许|未收到页面回执/.test(p.dialog)) {
        activity.set(k,{tick,calls:p.calls});
      } else if(p.calls-prev.calls>=3) idle.push(k);
    }
    row.roles.disabled=watching;
    if(watching) row.roles.value=String(f.roles);
    row.badge.textContent=mode==='live' && afk.length ? 'AFK '+afk.join(',') :
      mode==='live' && offline.length ? '断线 '+offline.join(',') : idle.length ? '无输入 '+idle.join(',') : mode==='live' && active ? '挂机中' : states[mode];
    row.el.dataset.state=mode==='live' && (afk.length||offline.length||idle.length) ? 'error' : mode;
    row.alert.textContent=mode==='error'?f.message:(f.resourceWait||'');
    if(f.resourceWait) row.badge.textContent='等待资源';
    const blocked=['starting','stopping'].includes(mode);
    controls(row,active ? [['停挂','pauseFlorr',blocked],['停止','unwatchFlorr',blocked]] :
      [['挂机','huntFlorr',blocked],watching?['停止','unwatchFlorr',blocked]:['监控','watchFlorr']]);
    if(row.details.hidden) return;
    const stamp=f.updated ? new Date(f.updated*1000).toLocaleTimeString('zh-CN',{hour12:false}) : '';
    const about=watching ? f.message+' · '+stamp :
      '按人数准备 Florr A 至 F 独立配置和 Duo A 至 F 页面。挂机时自动监控。';
    const kids=[make('small',about)];
    if(active) kids.push(make('small','共享 Qwen · 已规划 '+f.plans+' 次 · 停挂保留监控'));
    if(active && f.strategy) kids.push(make('small',f.guide ? '已发送攻略 · '+f.guide+(f.choice?' · 选用第 '+f.choice+' 条':' · 按画面判断') : '未取得攻略 · 按画面规划'));
    if(active && f.basis) kids.push(make('small',(f.deep?'深入评估':'判断依据')+' · '+f.basis));
    const cards=make('div','','bg-players');
    for(const [k,p] of Object.entries(f.players||{})){
      const card=make('div');
      card.append(make('strong',k+' · '+(statusNames[f.states[k]]||'待确认')));
      if(p.dialog) card.append(make('small',p.dialog));
      for(const field of ['scene','hud']){
        if(!p[field]) continue;
        const img=make('img');
        img.alt=k+(field==='hud'?' 等级和经验条':' 实时画面');
        img.src=(field==='hud'?'data:image/png;base64,':'data:image/jpeg;base64,')+p[field];
        card.append(img);
      }
      if(p.xp!=null) card.append(make('small','经验条 '+p.xp+' px ('+(p.delta>0?'+':'')+p.delta+')'));
      card.append(make('small','攻击 '+p.attacks+' 轮 · 移动 '+p.moves));
      if(f.workers?.[k]) card.append(make('small','Lumine2 · '+f.workers[k].port+' · '+p.calls+' 次'));
      cards.append(card);
    }
    row.details.replaceChildren(...kids,cards);
  }
  return data=>{
    if(!data || pending) return;
    const f=data.florr||{};
    const watching=['live','stale','starting','stopping'].includes(f.mode);
    const active=data.jobs.filter(j=>!['failed','stopped'].includes(j.state));
    const n=active.length+Number(watching);
    const players=active.reduce((sum,j)=>sum+j.roles,0)+(watching?f.roles:0);
    count.textContent=n+' 款 · '+players+' 角色';
    stopAll.disabled=!n && !data.mcStarting;
    const florr=rows.get('florr')||create({id:'florr',name:'Florr'});
    showFlorr(florr,f,watching);
    for(const game of data.games){
      const row=rows.get(game.id)||create(game);
      const j=data.jobs.find(v=>v.game===game.id);
      const on=active.includes(j);
      const starting=!!data.mcStarting && game.id==='minecraft' && !on;
      row.roles.disabled=on || starting;
      if(on) row.roles.value=String(j.roles);
      row.el.dataset.state=starting?'starting':(j?.state||'off');
      row.badge.textContent=states[row.el.dataset.state];
      row.alert.textContent=[j?.error,j?.saveError].filter(Boolean).join(' · ');
      if(on && game.id==='minecraft' && j.result && !j.error && ['running','waiting'].includes(j.state)) {
        const stalled=Object.entries(j.result.net||{}).filter(([,v])=>v!=null && v<0.05).map(([k])=>k);
        if(!j.result.inputs || stalled.length) {
          row.badge.textContent=!j.result.inputs?'上局无输入':'上局未移动 '+stalled.join(',');
          row.el.dataset.state='error';
        }
      }
      const resume=['paused','pausing'].includes(j?.state);
      const full=starting || active.length>=data.limit;
      const inactive=j && game.id==='minecraft'
        ? [['续跑','retry',full],['新开','start',full]]
        : [['挂机','start',full]];
      controls(row,on ? [[resume?'继续':'暂停',resume?'resume':'pause',j.state==='stopping'],
          ['停止','stop',j.state==='stopping']] : inactive,j?.id);
      if(row.details.hidden) continue;
      const detail=j ? j.rounds+' 局 · '+j.inputs+' 次输入 · 每局 '+j.steps+' 步' :
        game.id==='minecraft' ? '本地服 · Mineflayer · 独立 Qwen 上下文 · 每局 3 步' : '单人本地策略 · 多人每局 5 步';
      row.details.replaceChildren(make('small',detail));
      if(!on && j && game.id==='minecraft')
        row.details.append(make('small','续跑沿用原 '+j.roles+' 人配置和计数，新开采用当前选择并清零计数。'));
      if(j?.result) {
        const r=j.result;
        row.details.append(make('small','上局'+(r.scoreLabel||'得分')+' '+(r.score??'—')));
        for(const [k,w] of Object.entries(r.workers||{})) {
          const role=r.roles?.[k];
          row.details.append(make('small',k+' · Lumine2 '+w.port+' · '+({play:'参与',hold:'等待',explore:'探索',follow:'跟随',survey:'观察'}[role?.task||role]||'等待')+(role?.text?' · '+role.text:'')));
          if(r.travel?.[k]!=null) row.details.append(make('small',k+' · 累计路程 '+r.travel[k]+' 格'));
        }
      }
    }
  };
};
