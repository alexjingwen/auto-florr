/* AutoPlay Web UI — 纯原生 JS，零依赖 */
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const S = {
    mode: 'web',
    logCursor: 0,
    logMaxId: 0,
    logShown: 0,      // 当前日志区实际显示的条数（清空后从 0 重新计）
    follow: true,
    toastTimer: null,
    state: null,
    busy: false,
    floatMode: null,   // 原生浮窗开关（'native' | null）
  };

  // 所有进入 innerHTML 的动态文本都先转义，避免特殊字符破坏布局或注入
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  const modelLabel = (m) => {
    if (!m) return '没有可用模型';
    const drive = { native: '原生动作', intent: '视觉意图', none: '纯文本' }[m.drive] || '';
    return `${m.name} · ${m.source} · ${drive}`;
  };

  function toast(msg, kind) {
    const el = $('#toast');
    el.textContent = msg;
    el.className = 'toast' + (kind ? ' ' + kind : '');
    el.hidden = false;
    clearTimeout(S.toastTimer);
    S.toastTimer = setTimeout(() => { el.hidden = true; }, 3800);
  }

  async function api(path, body) {
    const opt = body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    };
    try {
      const r = await fetch(path, opt);
      return await r.json();
    } catch (e) {
      toast('无法连接本地服务：' + e.message, 'err');
      return { ok: false, error: e.message };
    }
  }

  function driveLabel(m) {
    return { native: '能直接出动作', intent: '看画面给意图', none: '不能看图' }[m.drive] || '';
  }

  function adaptiveWeb(d) {
    return d.mode !== 'local' && $('#webStrategy').value === 'adaptive'
      && d.webGames.find(g => g.id === d.selectedWeb)?.engine !== 'fps';
  }

  function renderHealth(d) {
    const h = {...d.health};
    if (adaptiveWeb(d) && h.checks?.some(c => c.key === 'gateway')) {
      const ready = h.plannerConfigured && h.mlxLoaded;
      h.checks = h.checks.map(c => c.key !== 'gateway' ? c : {
        key:'infer', label:'自主规划', ok:ready, optional:true,
        text: h.plannerConfigured ? 'Qwen · 已配置' : '缺少 Qwen 配置',
        hint: h.mlxLoaded ? 'Lumine2 已加载' : '连续操作需启动 Lumine2'
      });
      if (h.checks.find(c => c.key === 'browser')?.ok) {
        h.title = '自主规划';
        h.sub = '每步检查操作结果，遇到停滞重新规划';
        h.tone = ready ? 'good' : 'warn';
      }
      h.needMlx = !h.mlxLoaded;
    }
    const hero = $('#heroCard');
    hero.classList.remove('tone-good', 'tone-warn', 'tone-bad');
    hero.classList.add('tone-' + (h.tone || 'muted'));
    $('#healthTitle').textContent = h.title || '—';
    $('#healthSub').textContent = h.sub || '';
    $('#serviceNote').textContent = h.serviceNote || '';
    // 顶栏环境灯
    const pill = $('#envPill');
    pill.className = 'env-pill ' + (h.tone || '');
    pill.querySelector('span:last-child').textContent =
      h.tone === 'good' ? '运行正常' : h.tone === 'warn' ? '需注意' : h.tone === 'bad' ? '异常' : '检测中';

    const wrap = $('#checks');
    const checks = h.checks || [];
    const checkIcons = { infer: '◈', browser: '◎', engine: '⚙', static: '▦', mc: '⛏' };
    wrap.innerHTML = checks.map(c => {
      const cls = c.ok ? '' : (c.optional ? ' is-warn' : ' is-bad');
      return `<div class="check${cls}">
        <div class="check-top"><span class="dot"></span><span class="check-label">${esc(c.label)}</span><span class="check-ico">${checkIcons[c.key] || '·'}</span></div>
        <div class="check-val">${esc(c.text)}</div>
        <div class="check-hint">${esc(c.hint)}</div>
      </div>`;
    }).join('');

    // 启动/停止模型服务：按真实运行状态切换
    const fixBtn = $('#btnStartService');
    fixBtn.hidden = !h.needMlx && !d.serviceRunning;
    fixBtn.textContent = d.serviceRunning ? '停止模型' : '启动模型';
    fixBtn.classList.toggle('btn-danger-ghost', !!d.serviceRunning);
    fixBtn.classList.toggle('btn-ghost', !d.serviceRunning);
  }

  function renderModel(d) {
    const sel = $('#modelSelect');
    const models = d.models || [];
    const cur = d.model ? d.model.id : '';
    sel.innerHTML = models.map(m =>
      `<option value="${esc(m.id)}"${m.id === cur ? ' selected' : ''}>${esc(modelLabel(m))}</option>`
    ).join('') || '<option value="">没有可用模型</option>';
    const info = $('#modelInfo');
    const m = d.model;
    if (!m) { info.textContent = '没有可用模型 · 请先添加模型'; info.className = 'model-info warn'; }
    else {
      const bits = [m.source, m.params];
      if (m.sizeGB) bits.push(m.sizeGB + 'GB');
      bits.push(driveLabel(m));
      info.textContent = bits.join(' · ');
      info.className = 'model-info ' + ((m.drive !== 'none' && m.ready) ? 'good' : 'warn');
    }
  }

  function iconHtml(it, isLocal) {
    const icons = {
      lights:'M9 18h6m-5 3h4M8 15c0-3-3-3-3-7a7 7 0 0 1 14 0c0 4-3 4-3 7Z',
      mine:'M12 2v4m0 12v4M2 12h4m12 0h4M5 5l3 3m8 8 3 3m0-14-3 3M8 16l-3 3M6 12a6 6 0 1 0 12 0 6 6 0 0 0-12 0',
      target:'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M8 12a4 4 0 1 0 8 0 4 4 0 0 0-8 0M12 12l8-8',
      runner:'M2 9h6M3 14h3m4-10 10 8-10 8 2-8Z',
      coord:'M12 2v6m0 8v6M2 12h6m8 0h6M4 12a8 8 0 1 0 16 0 8 8 0 0 0-16 0',
      dock:'M12 2 19 12 12 22 5 12ZM12 8 15 12 12 16 9 12Z',
      fps:'M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5m-9 5v10',
      g2048:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'
    };
    if (!isLocal && Object.hasOwn(icons,it.id)) return `<svg viewBox="0 0 24 24"><path d="${icons[it.id]}"/></svg>`;
    if (isLocal && it.icon) return `<img src="/api/icon?path=${encodeURIComponent(it.icon)}" alt="">`;
    return esc(it.icon) || (isLocal ? '🎮' : '🌐');
  }

  function renderGames(d) {
    const isLocal = d.mode === 'local';
    const items = isLocal ? d.localGames : d.webGames;
    const selected = isLocal ? d.selectedLocal : d.selectedWeb;
    $('#scanHint').textContent = isLocal
      ? `已检测到 ${items.length} 款` + (selected ? ' · 已选中' : ' · 点卡片选择')
      : `${items.length} 个游戏网页` + (selected ? ' · 已选中' : ' · 点卡片选择');

    const grid = $('#gameGrid');
    const key = JSON.stringify([items, selected, isLocal]);
    if (S.gridKey === key) return;
    S.gridKey = key;
    if (!items.length) {
      grid.innerHTML = `<div class="empty-hint">${isLocal
        ? '未检测到已安装的游戏，点右上「添加」手动选一个应用。'
        : '暂无游戏网页，点右上「添加」粘贴网址即可。'}</div>`;
      return;
    }
    grid.innerHTML = items.map(it => {
      const sel = it.id === selected;
      const sub = isLocal ? (it.source || it.kind || '') : (it.custom ? it.url : it.note);
      return `<button type="button" aria-pressed="${sel}" class="game-card${sel ? ' selected' : ''}" data-id="${esc(it.id)}">
        <div class="game-icon">${iconHtml(it, isLocal)}</div>
        <div class="game-meta"><div class="game-name">${esc(it.name)}</div><div class="game-sub">${esc(sub)}</div></div>
        <span class="game-tag" aria-hidden="true">✓</span>
      </button>`;
    }).join('');
    $$('.game-card').forEach(el => el.addEventListener('click', () => selectGame(el.dataset.id)));
  }

  function renderPlanner(d) {
    const active = d.mcLoop && d.mcPlanner === 'qwen';
    const canPlan = $('#mcPolicy').value === 'model' && d.model && d.model.id === 'mlx:lumine2';
    const toggle = $('#mcPlanner'), goal = $('#mcGoal'), count = $('#mcGoalCount');
    const research = $('#mcResearch');
    const mission = d.mcMission;
    $('#mcPlannerBox').hidden = !canPlan && !active;
    $('#modelSelect').disabled = !!active;
    if (d.mcLoop) toggle.checked = !!active;
    else if (!canPlan) toggle.checked = false;
    if (mission && (active || (!S.restoredMission && mission.status === 'paused'))) {
      goal.value = mission.goal;
      count.value = mission.goalCount;
      research.checked = mission.researchEnabled !== false;
      S.restoredMission = true;
    }
    toggle.disabled = goal.disabled = count.disabled = research.disabled = S.busy || !!d.mcLoop;
    $('#mcGoals').hidden = !toggle.checked;
    $('#mcResearchField').hidden = !toggle.checked;
    $('#mcResearchNote').hidden = !toggle.checked || !research.checked;
    $('#mcCountField').hidden = goal.value !== 'collect_oak';
    const paused = mission && mission.status === 'paused';
    $('#mcPausedHint').hidden = !paused || !!d.mcLoop || !!canPlan;
    $('#mcPlanHint').textContent = !toggle.checked
      ? (paused ? '上次任务已暂停，开启千问规划后可手动继续。'
        : '千问负责总目标和阶段计划，Lumine 2 根据画面连续操作。')
      : goal.value === 'collect_oak'
        ? '按背包总量验收。达到步数上限时保存进度，可手动继续。'
        : '千问制定通关路线，当前可执行木材采集。遇到尚未支持的阶段会停止并说明原因。';
    if (toggle.checked && !d.mcLoop) $('#btnMcAutoText').textContent = paused ? '开始新任务' : '开始千问规划';
    $('#mcMission').hidden = !mission || !toggle.checked;
    if (!mission || !toggle.checked) return;
    const label = {planning: '规划中', running: '执行中', completed: '已完成', paused: '已暂停',
      blocked: '受阻', failed: '失败', cancelled: '已停止'}[mission.status] || '';
    const measured = Number.isInteger(mission.progress) && mission.target > 0;
    $('#mcMissionPhase').textContent = [active ? '' : '上次任务', mission.phase, label].filter(Boolean).join(' · ');
    $('#mcMissionProgress').textContent = [
      measured ? mission.progress + ' / ' + mission.target : '',
      '规划 ' + (mission.plannerCalls || 0) + ' 次', '动作请求 ' + (mission.steps || 0) + ' 步'
    ].filter(Boolean).join(' · ');
    const bar = $('#mcProgress');
    bar.hidden = !measured;
    if (measured) { bar.max = mission.target; bar.value = mission.progress; }
    $('#mcInstruction').textContent = mission.instruction || '';
    $('#mcResearchStatus').hidden = !mission.research;
    $('#mcResearchStatus').textContent = mission.research || '';
    $('#mcMissionReason').hidden = !mission.reason;
    $('#mcMissionReason').textContent = mission.reason || '';
    const plan = Array.isArray(mission.plan) ? mission.plan : [];
    $('#mcPlanDetails').hidden = !plan.length;
    $('#mcPlanSummary').textContent = ['阶段计划', mission.next ? '下一步 ' + mission.next : '',
      mission.plannerModel].filter(Boolean).join(' · ');
    $('#mcPlan').innerHTML = plan.map(item =>
      '<li' + (item === mission.phase ? ' aria-current="step"' : '') + '>' + esc(item) + '</li>').join('');
    const resume = $('#btnMcResume');
    resume.hidden = !paused || !!d.mcLoop;
    resume.disabled = !!d.running || S.busy || !!d.autoLoop;
    resume.textContent = '继续上次任务 · ' + (mission.goal === 'collect_oak'
      ? '凑齐 ' + mission.goalCount + ' 块橡木原木' : '通关');
  }

  function renderControl(d) {
    $('#tabLocal').classList.toggle('active', d.mode === 'local');
    $('#tabWeb').classList.toggle('active', d.mode === 'web' || d.mode === 'auto');
    $('#modeRow').hidden = d.mode !== 'local';
    // 后台自动玩 banner：auto 模式进行中时高亮，按钮变"停止后台玩"
    const web = d.mode !== 'local';
    document.body.classList.toggle('web-mode', web);
    $('#webResult').hidden = !web;
    const result = d.webResult;
    if (result) {
      $('#resultGame').textContent = result.name;
      $('#statSteps').textContent = result.steps;
      $('#statInputs').textContent = result.inputs ?? '—';
      $('#statScore').textContent = result.score ?? '—';
      $('#statLabel').textContent = result.scoreLabel || '得分';
      const method = {adaptive:'自主规划',keyboard:'键盘',keys:'键盘',pointer:'点击',drag:'拖拽',typing:'文本'}[result.channel] || '通用';
      $('#statEnd').textContent = method + ' · ' + (result.stopped === 'steps' ? '达到设定步数' : result.stopped);
    }
    const autoOn = !!d.autoLoop && !d.mcLoop;
    $('#autoBanner').hidden = !web && !autoOn;
    $('#mcBanner').hidden = web && !d.mcLoop;
    $('#autoBanner').classList.toggle('active', autoOn);
    $('#btnAutoText').textContent = autoOn ? '停止轮换' : '开始轮换';
    $('#btnAuto').disabled = S.busy || !!d.mcLoop || (d.running && !autoOn);
    // Minecraft 后台玩 banner：mcLoop 进行中时高亮，按钮变「停止 MC 后台玩」
    const mcOn = !!d.mcLoop;
    $('#mcBanner').classList.toggle('active', mcOn);
    $('#btnMcAutoText').textContent = mcOn ? '停止 MC 后台玩' : '开始 MC 后台玩';
    $('#btnMcAuto').disabled = !mcOn && (S.busy || autoOn || !!d.running);
    const control = $('#mcPolicy');
    if (mcOn && d.mcPolicy) control.value = d.mcPolicy;
    control.disabled = S.busy || mcOn;
    const frames = $('#mcMlxFrames');
    frames.hidden = control.value !== 'model' || !d.model || d.model.kind !== 'mlx';
    frames.disabled = control.disabled;
    if (mcOn && d.mcMlxFrames) frames.value = String(d.mcMlxFrames);
    const imagePlanner = control.value === 'legacy' && d.mcGuides?.enabled;
    $('#btnMcGuide').hidden = $('#mcGuideStatus').hidden = !imagePlanner;
    $('#mcPolicyHint').textContent = {
      legacy: imagePlanner ? 'Qwen 根据画面联网规划，视觉模型自主操作，每轮结束后自动续跑。'
        : '当前未启用 Qwen 图像规划。视觉模型自主操作，每轮结束后自动续跑。',
      observe: '只记录画面、模型输出与延迟。不会移动、挖掘或切换模型。',
      model: '视觉模型根据画面移动、挖掘和放置，超时或缺少第一人称画面时停下。'
    }[control.value];
    renderPlanner(d);
    if ($('#mcPlanner').checked) {
      $('#mcPolicyHint').textContent = '千问接收任务和游戏状态摘要。Lumine 2 控制动作，Mineflayer 在游戏内执行。达到步数上限后暂停。';
    }
    const ms = d.mcStats || {};
    const details = $('#mcLastModel');
    details.hidden = !ms.policy;
    const views = {voxel: '体素简图', offscreen: '离屏 3D', schematic: '状态图'};
    const actual = (ms.actualModels || []).join(' → ') || '未执行';
    const rendered = (ms.viewModes || []).map(v => views[v] || v).join(' / ') || '未出图';
    details.textContent = [actual, rendered, '非空动作 ' + (ms.nonEmpty || 0),
      ms.policy === 'model' ? '直控执行 ' + (ms.modelActions || 0) : '',
      '过期 ' + (ms.stale || 0), ms.ageP95Ms == null ? '' : '动作延迟 P95 ' + ms.ageP95Ms + ' ms',
      ms.error || ''].filter(Boolean).join(' · ');
    const st = $('#mcStats');
    st.hidden = !ms.rounds || $('#mcPlanner').checked;
    st.textContent = ms.rounds
      ? `已跑 ${ms.rounds} 轮 · 上轮 ${ms.parseOk}/${ms.steps} 解析成功 · ${ms.commandsSent || 0} 步实际输入 · 位移 ${Number(ms.travel || 0).toFixed(1)} 格(累计 ${Number(ms.totalTravel || 0).toFixed(1)})` : '';
    $('#btnMcGuide').disabled = S.busy;
    $('#btnMcGuide').title = '请求 Qwen 在下一轮重新搜索攻略';
    $('#mcGuideStatus').textContent = 'Qwen 自主规划 · 无动作辅助';
    $('#mcGuideStatus').title = 'Lumine2 根据画面选择操作，Mineflayer 仅转发输入';
    const msrv = d.mcServer || {};
    const srvBtn = $('#btnMcServer');
    srvBtn.textContent = '本地服：' + (msrv.running ? '在线' : '未启动');
    srvBtn.classList.toggle('online', !!msrv.running);
    srvBtn.disabled = S.busy || mcOn;
    srvBtn.title = msrv.running
      ? (msrv.managed ? '点击停止由本软件启动的本地 MC 服' : '当前为外部已有的 MC 服，不会被本软件停止')
      : '点击启动本地 26.1 离线 MC 服';
    // 步数以选中游戏的后端配置为准；用户正在编辑时不打断
    if (document.activeElement !== $('#stepsInput') && d.steps != null) {
      $('#stepsInput').value = d.steps;
    }
    $('#controllerSelect').value = d.controller || 'input';
    const mine = d.controller === 'mineflayer';
    $('#mcFields').hidden = !mine;
    $('#controlWrap').classList.toggle('disabled', mine);
    $('#controlCheck').disabled = mine;
    $('#controlCheck').checked = !!d.allowControl && !mine;
    if (document.activeElement !== $('#mcHost')) $('#mcHost').value = d.mcHost || '127.0.0.1';
    if (document.activeElement !== $('#mcPort')) $('#mcPort').value = d.mcPort || '25565';

    const scope = $('#scopeHint');
    const fps = web && d.webGames.find(g => g.id === d.selectedWeb)?.engine === 'fps';
    const strategy = $('#webStrategy'), goal = $('#agentGoal');
    const target = web ? 'web:' + d.selectedWeb : 'local:' + d.selectedLocal;
    if (goal.dataset.target !== target) {
      goal.value = '';
      goal.dataset.target = target;
    }
    strategy.hidden = !web;
    goal.hidden = web ? !adaptiveWeb(d) : mine && $('#mcPlanner').checked;
    $('#planning').hidden = fps || (!web && goal.hidden);
    goal.placeholder = !web && mine && control.value === 'legacy'
      ? '可选目标，末尾可加 [inventory:item_id=数量]' : '可选目标，例如收集三颗星';
    strategy.disabled = goal.disabled = !!(d.running || d.autoLoop || mcOn || S.busy);
    if (web) {
      const selected = d.webGames.find(g => g.id === d.selectedWeb);
      scope.className = 'safety-hint';
      scope.textContent = selected?.engine === 'fps' ? '独立 Hybrid 引擎 · 需安装 3D 运行环境'
        : adaptiveWeb(d) ? '游戏画面、文字和目标会发送到配置的 Qwen 服务。仅使用可信游戏页，建议先试 3 步。'
        : (selected?.custom || selected?.source === '在线') ?
          '通用模式会将游戏画面和页面文字发给本地模型。请只使用可信的游戏页面。'
        : '本地策略 · 只读取游戏画面和页面状态，无需模型推理';
    } else if (mine) {
      const off = !(d.mcProbe && d.mcProbe.offscreenReady);
      scope.textContent = '免占用模式：不截屏、不动键鼠、不启动客户端、不占桌面。'
        + (off ? ' 优先尝试体素简图，失败后改用状态图。' : '');
      scope.className = 'safety-hint warn';
    } else if (d.allowControl) {
      scope.textContent = '已允许接管键鼠：开始后会移动鼠标、按键并启动游戏。';
      scope.className = 'safety-hint warn';
    } else {
      scope.textContent = '默认只观察画面，不移动鼠标、不按键、不启动游戏。';
      scope.className = 'safety-hint';
    }

    if (!web && !mine && d.model?.id === 'mlx:lumine2' && d.health?.plannerConfigured)
      scope.textContent += ' 窗口画面与目标会发送到 Qwen。';
    const rs = $('#runState');
    rs.className = 'run-state tone-' + (d.runStatus.tone || 'muted');
    $('#runText').textContent = d.runStatus.text || '待机';
    const anyRunning = !!d.running || !!d.autoLoop || !!d.mcLoop;
    $('#btnPlay').disabled = anyRunning || S.busy;
    $('#btnStop').disabled = !anyRunning;
    $('#liveDot').classList.toggle('live', anyRunning);
  }

  function appendLogs(logs) {
    // 按 id 去重：refresh 拉全量时也不能把已有日志重复刷进 DOM
    const fresh = logs.filter(ln => ln.id > S.logMaxId);
    if (!fresh.length) return;
    const body = $('#logBody');
    const empty = $('#logEmpty');
    if (empty) empty.remove();
    for (const ln of fresh) {
      const line = document.createElement('div');
      line.className = 'log-line tag-' + (ln.tag || 'out');
      const ts = ln.ts ? `<span class="log-ts">[${esc(ln.ts)}]</span>` : '';
      line.innerHTML = `${ts}<span class="log-text"></span>`;
      line.querySelector('.log-text').textContent = ln.text;
      body.appendChild(line);
      if (ln.id > S.logMaxId) S.logMaxId = ln.id;
    }
    S.logShown += fresh.length;
    // 限制 DOM 行数
    while (body.children.length > 2000) { body.removeChild(body.firstChild); S.logShown--; }
    if (S.logShown < 0) S.logShown = 0;
    if (S.follow) body.scrollTop = body.scrollHeight;
    $('#logCount').textContent = S.logShown + ' 条';
  }

  // ---------------- 后台浮窗（原生 WKWebView 置顶窗口，经 JS 桥接） ----------------
  function isNative() {
    return !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.autoplay);
  }
  function nativeFloat(action) {
    if (!isNative()) return false;
    window.webkit.messageHandlers.autoplay.postMessage({ action: action });
    return true;
  }
  function syncFloatBtn() {
    const b = $('#btnFloat');
    if (b) b.classList.toggle('active', !!S.floatMode);
    if (b) b.title = S.floatMode ? '关闭后台浮窗' : '后台浮窗（置顶可拖动）';
  }
  // 原生层回传浮窗开关状态，保持按钮高亮一致
  window.__nativeFloat = function(open) { S.floatMode = open ? 'native' : null; syncFloatBtn(); };
  // 浮窗「回主界面」后的可观测反馈
  window.__nativeFocus = function() { toast('已回到主界面', 'ok'); };
  function openFloat() {
    if (S.floatMode) return;
    if (nativeFloat('floatOpen')) {
      S.floatMode = 'native'; syncFloatBtn();
      return;
    }
    // 非原生容器（如普通浏览器调试）下无原生浮窗能力，给出明确提示
    toast('后台浮窗需在 AutoPlay 桌面应用中使用', 'err');
  }
  function closeFloat() {
    nativeFloat('floatClose');
    S.floatMode = null; syncFloatBtn();
  }

  const renderBackground = window.backgroundPanel($('#backgroundPanel'));
  function render(d) {
    renderBackground(d.background);
    S.state = d;
    renderHealth(d);
    renderModel(d);
    renderGames(d);
    renderControl(d);
    appendLogs(d.logs || []);
    S.logCursor = d.logCursor;
  }

  async function poll() {
    try {
      const r = await fetch('/api/state?since=' + S.logCursor);
      const d = await r.json();
      if (d.ok) render(d);
    } catch (e) { /* 下一拍重试 */ }
    setTimeout(poll, 700);
  }

  async function act(path, body, okMsg) {
    const r = await api(path, body);
    if (r.ok === false) { toast(r.error || '操作失败', 'err'); return false; }
    if (okMsg) toast(okMsg, 'ok');
    await refresh();
    return true;
  }

  async function refresh() {
    const r = await api('/api/state?since=0');
    if (r.ok) render(r);
  }

  function selectGame(id) {
    act('/api/select', { mode: S.state.mode, id });
  }

  function openAdd() {
    const local = S.state.mode === 'local';
    $('#modalTitle').textContent = local ? '添加本地游戏' : '添加游戏网页';
    $('#modalBody').innerHTML = local
      ? `<label>应用路径（.app 或游戏目录）</label>
         <input id="addPath" type="text" placeholder="/Applications/某游戏.app">
         <div class="modal-actions"><button class="btn btn-ghost" data-close>取消</button><button class="btn btn-primary" id="doAdd">添加</button></div>`
      : `<label>游戏网址</label>
         <input id="addUrl" type="text" placeholder="http://127.0.0.1:8899/lights.html">
         <label>名称（可留空）</label>
         <input id="addName" type="text" placeholder="我的游戏">
         <div class="modal-actions"><button class="btn btn-ghost" data-close>取消</button><button class="btn btn-primary" id="doAdd">添加</button></div>`;
    $('#modalMask').hidden = false;
    $$('[data-close]').forEach(b => b.onclick = () => $('#modalMask').hidden = true);
    $('#doAdd').onclick = async () => {
      if (local) {
        const path = $('#addPath').value.trim();
        if (!path) return toast('请填应用路径', 'err');
        if (await act('/api/add-local', { path }, '已添加')) $('#modalMask').hidden = true;
      } else {
        const url = $('#addUrl').value.trim();
        if (!url) return toast('请填游戏网址', 'err');
        if (await act('/api/add-web', { url, name: $('#addName').value.trim() }, '已添加')) $('#modalMask').hidden = true;
      }
    };
  }

  // ---------------- 事件绑定 ----------------
  function bind() {
    $('#btnFloat').onclick = () => { if (S.floatMode) closeFloat(); else openFloat(); };
    $('#btnRefresh').onclick = async () => { await act('/api/scan', {}, '已重新检测'); };
    $('#btnStartService').onclick = async () => {
      const stop = !!(S.state && S.state.serviceRunning);
      await act(stop ? '/api/service/stop' : '/api/service/start', {}, stop ? '已停止模型' : '正在启动模型');
    };
    $$('.tab').forEach(t => t.onclick = () => act('/api/mode', { mode: t.dataset.mode }));
    $('#btnAdd').onclick = openAdd;
    $('#modalClose').onclick = () => $('#modalMask').hidden = true;
    $('#modalMask').onclick = (e) => { if (e.target.id === 'modalMask') $('#modalMask').hidden = true; };

    $('#modelSelect').onchange = (e) => act('/api/model', { id: e.target.value }, '模型已切换');
    $('#controllerSelect').onchange = (e) => act('/api/controller', { value: e.target.value });
    $('#controlCheck').onchange = (e) => act('/api/controller', { value: $('#controllerSelect').value, allowControl: e.target.checked });
    $('#mcHost').onchange = (e) => act('/api/controller', { value: 'mineflayer', mcHost: e.target.value });
    $('#mcPort').onchange = (e) => act('/api/controller', { value: 'mineflayer', mcPort: e.target.value });

    $('#stepsInput').onchange = async (e) => {
      const raw = String(e.target.value).trim();
      const v = /^\d+$/.test(raw) ? parseInt(raw, 10) : NaN;
      if (!(v >= 1 && v <= 100)) { toast('步数需为 1-100 的整数', 'err'); e.target.value = S.state.steps; return; }
      const r = await api('/api/steps', { steps: v });
      if (r.ok === false) { toast(r.error || '步数设置失败', 'err'); e.target.value = S.state.steps; }
      else S.state.steps = v; // 后端已确认，本地同步避免下次轮询回退
    };

    $('#webStrategy').onchange = () => {
      renderControl(S.state);
      renderHealth(S.state);
    };
    const minecraftControls = () => ({
      mcPolicy: $('#mcPolicy').value,
      mcMlxFrames: $('#mcMlxFrames').hidden ? 1 : Number($('#mcMlxFrames').value)
    });
    $('#btnPlay').onclick = async () => {
      const steps = parseInt($('#stepsInput').value);
      // 手动开始只用当前标签的 mode（local/web）；auto 由专门的后台按钮控制
      const tabMode = $('#tabLocal').classList.contains('active') ? 'local' : 'web';
      const body = {
        mode: tabMode, adaptive: adaptiveWeb(S.state),
        goal: $('#agentGoal').hidden ? '' : $('#agentGoal').value.trim(),
        steps: isNaN(steps) ? 0 : steps,
        controller: $('#controllerSelect').value,
        mcHost: $('#mcHost').value.trim(),
        mcPort: $('#mcPort').value.trim(),
        allowControl: $('#controlCheck').checked,
      };
      if (tabMode === 'local' && body.controller === 'mineflayer') {
        if ($('#mcPlanner').checked) return startMinecraft(false);
        Object.assign(body, minecraftControls());
      }
      S.busy = true; renderControl(S.state);
      const r = await api('/api/play', body);
      S.busy = false;
      if (r.ok === false) toast(r.error, 'err');
      else if (r.msg) toast(r.msg, 'ok');
      await refresh();
    };
    $('#btnStop').onclick = async () => act('/api/stop', {}, '已停止');
    $('#mcPolicy').onchange = () => renderControl(S.state);
    $('#mcPlanner').onchange = $('#mcGoal').onchange = $('#mcResearch').onchange = () => renderControl(S.state);
    $('#btnMcAuto').onclick = () => startMinecraft(false);
    $('#btnMcResume').onclick = () => startMinecraft(true);
    async function startMinecraft(resume) {
      const steps = parseInt($('#stepsInput').value, 10);
      if (S.state.mcLoop) {
        if (!resume) await act('/api/stop', {}, '已停止 MC 后台玩');
        return;
      }
      if (!(steps >= 1 && steps <= 100)) { toast('步数需为 1-100 的整数', 'err'); return; }
      const body = {
        mode: 'mc', steps, ...minecraftControls(),
        mcHost: $('#mcHost').value.trim(),
        mcPort: $('#mcPort').value.trim(),
      };
      if (resume) {
        const previous = S.state.mcMission;
        if (!previous || previous.status !== 'paused' || !previous.missionId) return;
        if (body.mcHost !== previous.host || Number(body.mcPort) !== Number(previous.port)) {
          toast('请切回上次任务所用的 Minecraft 服务器再继续', 'err');
          return;
        }
        body.mcResumeId = previous.missionId;
        $('#mcGoal').value = previous.goal;
        $('#mcGoalCount').value = previous.goalCount;
      }
      if ($('#mcPlanner').checked) {
        body.mcPlanner = 'qwen';
        body.mcResearch = $('#mcResearch').checked;
        body.mcGoal = $('#mcGoal').value;
        body.mcGoalCount = resume || body.mcGoal === 'collect_oak' ? Number($('#mcGoalCount').value) : 3;
        if (!Number.isInteger(body.mcGoalCount) || body.mcGoalCount < 1 || body.mcGoalCount > 64) {
          toast('橡木原木目标数量需为 1 到 64 的整数', 'err');
          return;
        }
      }
      S.busy = true; renderControl(S.state);
      const r = await api('/api/play', body);
      S.busy = false;
      if (r.ok === false) toast(r.error, 'err');
      else toast(r.msg || 'MC 后台玩已启动，零键鼠零桌面', 'ok');
      await refresh();
    }
    $('#btnMcServer').onclick = async () => {
      const running = !!(S.state && S.state.mcServer && S.state.mcServer.running);
      if (running && !(S.state.mcServer.managed)) {
        toast('当前是外部 MC 服，本软件不会停止它', 'warn');
        return;
      }
      await act('/api/mc/server', {
        action: running ? 'stop' : 'start',
        port: $('#mcPort').value.trim(),
      }, running ? '本地 MC 服已停止' : '本地 MC 服已启动');
    };
    $('#btnMcGuide').onclick = async () => {
      S.busy = true; renderControl(S.state);
      const r = await api('/api/mc/guides/refresh', { force: true });
      S.busy = false;
      if (r.ok === false) toast(r.error || '攻略刷新失败', 'err');
      else toast(r.guideRefresh && r.guideRefresh.changed ? '已请求 Qwen 下一轮重新搜索攻略' : '攻略已是最新', 'ok');
      await refresh();
    };
    $('#btnAuto').onclick = async () => {
      const steps = parseInt($('#stepsInput').value);
      const isOn = !!S.state.autoLoop && !S.state.mcLoop;
      if (isOn) {
        await act('/api/stop', {}, '已停止后台自动玩');
      } else {
        S.busy = true; renderControl(S.state);
        const r = await api('/api/play', { mode: 'auto', adaptive: adaptiveWeb(S.state), goal: adaptiveWeb(S.state) ? $('#agentGoal').value.trim() : '', steps: isNaN(steps) ? 0 : steps });
        S.busy = false;
        if (r.ok === false) toast(r.error, 'err');
        else toast('后台自动玩已启动，不占用键鼠和桌面', 'ok');
        await refresh();
      }
    };

    $('#logBody').onscroll = (e) => {
      const el = e.target;
      S.follow = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      $('#logAuto').textContent = S.follow ? '自动滚动 · 上滚可查看历史' : '已暂停滚动 · 点击查看最新';
    };
    $('#logAuto').onclick = () => { S.follow = true; const b = $('#logBody'); b.scrollTop = b.scrollHeight; };
    $('#btnClearLog').onclick = () => {
      $('#logBody').innerHTML = '<div class="log-empty" id="logEmpty">'
        + '<svg viewBox="0 0 24 24"><path d="M4 4h16v16H4zM8 9h8M8 13h8M8 17h5"/></svg>'
        + '<p>运行日志会在这里实时显示</p>'
        + '<div class="guide">'
        + '<div class="guide-step"><span class="guide-num">1</span><div><b>选游戏</b><small>点左侧卡片选中目标游戏</small></div></div>'
        + '<div class="guide-step"><span class="guide-num">2</span><div><b>选模型</b><small>本地游戏需带视觉的模型</small></div></div>'
        + '<div class="guide-step"><span class="guide-num">3</span><div><b>开始自动玩</b><small>默认只观察，不动键鼠</small></div></div>'
        + '</div>'
        + '<div class="guide-note"><span class="lock">●</span> 安全默认：不移动鼠标、不按键、不启动游戏</div>'
        + '</div>';
      S.logMaxId = S.logCursor; // 以当前游标为基线，避免历史日志被重新追加
      S.logShown = 0;
      $('#logCount').textContent = '0 条';
    };

    // 关闭窗口时通知后端优雅退出
    // The native shell owns shutdown. Reloading a browser tab must not stop a running game.
  }

  bind();
  poll();
})();
