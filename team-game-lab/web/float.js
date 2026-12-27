(() => {
  const el = id => document.getElementById(id);
  const renderJobs = window.backgroundPanel(el('tasks'));
  const bridge = window.webkit?.messageHandlers?.autofloat;
  const native = (action, extra = {}) => bridge?.postMessage({action, ...extra});
  let dragging = false, cursor = 0, lastLine = '';
  el('head').onmousedown = e => {
    if (e.button !== 0 || e.target.closest('button')) return;
    dragging = true;
    native('dragStart');
    e.preventDefault();
  };
  window.onmousemove = () => { if (dragging) native('dragMove'); };
  window.onmouseup = window.onblur = () => {
    if (dragging) native('dragEnd');
    dragging = false;
  };
  el('pin').disabled = !bridge;
  el('pin').onclick = () => {
    const on = el('pin').getAttribute('aria-pressed') !== 'true';
    el('pin').setAttribute('aria-pressed', String(on));
    native('pin', {on});
  };
  el('mini').onclick = () => {
    const on = document.body.classList.toggle('mini');
    el('mini').textContent = on ? '展开' : '收起';
    el('mini').setAttribute('aria-expanded',String(!on));
    native('compact', {on});
  };
  el('home').onclick = () => bridge ? native('focusMain') : location.assign('/');
  el('close').onclick = () => bridge ? native('close') : window.close();
  el('stop').onclick = async () => {
    el('stop').disabled = true;
    try {
      const r = await fetch('/api/stop',{method:'POST',body:'{}'});
      const d = await r.json();
      if (!d.ok) el('log').textContent = d.error;
    } catch { el('log').textContent = '停止失败，请检查连接'; }
  };
  function render(d) {
    renderJobs(d.background);
    const busy = d.running || d.autoLoop || d.mcLoop;
    const jobs = d.background.jobs;
    const total = jobs.filter(j => ['running','waiting','pausing'].includes(j.state)).length + Number(busy);
    const paused = jobs.filter(j => j.state === 'paused').length;
    el('summary').textContent = total + ' 运行' + (paused ? ' · ' + paused + ' 暂停' : '');
    const afk = Object.entries(d.background.florr?.states || {}).filter(([,v])=>v==='afk');
    const mode = d.background.florr?.mode;
    if (mode==='live') el('summary').textContent = d.background.florr.hunting ? (d.background.florr.roles+' 人挂机中') : '监控中';
    if (mode==='stale') el('summary').textContent = '监控超时';
    if (mode==='live' && afk.length) el('summary').textContent = 'AFK Check · '+afk.map(([k])=>k).join('/');
    el('indicator').dataset.tone = total || mode==='live' ? 'active' : '';
    const local = d.mode === 'local';
    const game = (local ? d.localGames : d.webGames).find(g => g.id === (local ? d.selectedLocal : d.selectedWeb));
    el('primary').textContent = d.mcLoop ? 'Minecraft · 后台' : d.autoLoop ? '网页轮换' :
      (busy ? '主任务 · ' : '已选 · ') + (game?.name || '未选择');
    const info = [d.runStatus.text, d.steps + ' 步'];
    const mission = d.mcLoop && d.mcPlanner === 'qwen' ? d.mcMission : null;
    if (mission) {
      info.push(mission.phase || '正在准备');
      if (Number.isInteger(mission.progress) && mission.target > 0) {
        info.push(mission.progress + ' / ' + mission.target);
      }
    } else if (d.mcLoop) {
      info.push(d.mcStats.rounds + ' 轮', (d.mcStats.commandsSent || 0) + ' 步输入');
    }
    el('info').textContent = info.filter(Boolean).join(' · ');
    if (d.logCursor < cursor) lastLine = '';
    cursor = d.logCursor;
    for (const line of d.logs) if (line.text.trim()) lastLine = line.text.trim();
    el('log').textContent = lastLine || '暂无主任务日志';
    el('stop').disabled = !busy;
    el('stamp').textContent = '关闭浮窗不停止任务';
  }
  async function poll() {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(),5000);
    try {
      const r = await fetch('/api/state?since=' + cursor, {signal:abort.signal});
      const d = await r.json();
      if (!d.ok || !d.background) throw Error();
      render(d);
      el('tasks').inert = false;
    } catch {
      el('indicator').dataset.tone = 'lost';
      el('summary').textContent = '重连中';
      el('stamp').textContent = '连接中断 · 状态未更新';
      el('tasks').inert = el('stop').disabled = true;
      cursor = 0;
    } finally {
      clearTimeout(timer);
      setTimeout(poll,1000);
    }
  }
  poll();
})();
