// 每道题用真实浏览器事件更新指针。模型只见当前画面和同一条文字指令。
const name = 'AutoPlay-MultiVision29';
const entry = (await listTaskSpaces()).find(s => s.name === name);
if (entry && entry.ownership !== 'agent') throw Error('task control changed');
const task = entry ? await useTaskSpace(name) : await createTaskSpace(name);
if (entry) {
  const first=(await task.tabs()).find(t=>t.label==='p1');
  if(!first || first.openedBy==='unknown') throw Error('test page not owned');
}
const p = task.page('p1');
const fs = await import('node:fs/promises');
const {gameInput} = await import(cfg.module);
const url = cfg.url + '/arena.html';
const same = (a,b) => a[0]===b[0] && a[1]===b[1];
const outside = a => a.some((v,i)=>!Number.isInteger(v)||v<0||v>=cfg.bounds[i]);
async function check(){
  if(await p.url()!==url) throw Error('test page changed');
  if(!same(await p.evaluate(()=>[innerWidth,innerHeight]),cfg.bounds)) throw Error('viewport changed');
}
await p.goto(url);
console.log((await p.snapshot()).slice(0,200));
await check();
for (const [i,item] of cfg.items.entries()) {
  if(i<cfg.start) continue;
  const {scene,title,seed,icon} = item.scenario;
  let start = await p.evaluate(s=>window.setup(s),{scene,title,seed,icon});
  if(outside(start)) throw Error('invalid initial pointer');
  await p.mouse.move(...start,{label:'Initialize random game pointer'});
  const steps = [];
  for(let j=0; j<cfg.steps; j++) {
    await check();
    if(j>0) await p.evaluate(xy=>window.redraw35(xy),start);
    const pixels = await p.evaluate(()=>window.arm());
    const response = await fetch(cfg.url+'/'+cfg.token,{
      method:'POST', body:JSON.stringify({i,j,pixels})
    });
    if(!response.ok) throw Error('predictor failed '+response.status);
    const result = await response.json();
    const cmd = result.cmd;
    const end = cmd ? [start[0]+cmd.dx,start[1]+cmd.dy] : [...start];
    let status='continue';
    if(!cmd) status='invalid';
    else if(outside(end)) status='outside';
    else if(same(start,end) && !cmd.wheel && !cmd.keys.some(a=>a.length)) status='idle';
    else {
      // 菜单只允许一次点击。多次按下的整包直接拦截，绝不截取或补造一次点击。
      const count = cmd.keys.reduce((n,a,k)=>n+a.filter(key=>
        ['LB','RB','MB'].includes(key) && !(cmd.keys[k-1]||[]).includes(key)).length,0);
      if(count>1) status='multiple_clicks';
    }
    await check();
    if(status==='continue') {
      await gameInput(p,cmd,start,end,check);
      if(cmd.wheel) await p.waitForFunction(()=>events.some(e=>e.name==='wheel'),undefined,{timeout:1500});
    }
    const receipt = await p.evaluate(()=>window.receipt());
    const events = receipt.events;
    const downs = events.filter(e=>e.name==='mousedown');
    const ups = events.filter(e=>e.name==='mouseup');
    const clicked = downs.length>0;
    const position = events.filter(e=>['mousemove','mousedown','mouseup'].includes(e.name)).at(-1);
    const actual = position ? [position.x,position.y] : [...start];
    if(outside(actual)||downs.length!==ups.length) throw Error('unbalanced or outside receipt');
    if(status!=='continue' && events.length) throw Error('unexpected input during blocked turn');
    if(status==='continue' && !same(actual,end)) throw Error('pointer receipt mismatch');
    if(status==='continue' && !events.length) throw Error('missing input receipt');
    const dragged = clicked && events.slice(events.indexOf(downs[0])+1,events.indexOf(ups[0]))
      .some(e=>e.name==='mousemove');
    const hit = clicked && receipt.inside && !dragged && downs.length===1 &&
      !events.some(e=>e.name==='keydown'||e.name==='wheel');
    if(clicked) status=hit?'hit':'miss';
    if(status==='continue' && j+1===cfg.steps) status='limit';
    steps.push({...result,start,end:actual,status,clicked,hit,receipt});
    if(status!=='continue') break;
    start=actual;
  }
  // 终止后才读取几何判据。它们不影响输入、重绘或停止决策。
  const metrics = await p.evaluate(path=>path.map(({start,end})=>{
    if(!state.t) return {closer:false,entered:false,inside:false};
    const distance = a => Math.hypot(a[0]-state.t[0],a[1]-state.t[1]);
    const inside = a => Math.abs(a[0]-state.t[0])<94 && Math.abs(a[1]-state.t[1])<34;
    const before=distance(start),after=distance(end);
    return {before,after,closer:after<before,entered:!inside(start)&&inside(end),inside:inside(end)};
  }),steps.map(({start,end})=>({start,end})));
  steps.forEach((s,j)=>Object.assign(s,metrics[j]));
  const report={...item,tag:cfg.tag,model:cfg.model,limit:cfg.steps,steps};
  const file=cfg.dest+'/'+item.id+'.json';
  await fs.writeFile(file+'.part',JSON.stringify(report)+'\n',{mode:0o600});
  await fs.rename(file+'.part',file);
  console.log(i+1,icon,scene,steps.length,steps.at(-1).status);
}
