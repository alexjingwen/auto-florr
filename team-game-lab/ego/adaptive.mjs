// The browser receives bounded actions only. It has no model configuration.
// Match team_vision.packet even for callers that send a raw model action.
const buttons = new Map([['LB','left'], ['RB','right'], ['MB','middle']]);
const letters = 'abcdefghijklmnopqrstuvwxyz', digits = '0123456789';
const aliases = new Map();
for (const k of letters + digits + ";=,-./`[\\]'") aliases.set(k,k);
for (const k of letters) aliases.set('key'+k,k);
for (const k of digits) aliases.set('digit'+k,k);
for (const k of ['LB','RB','MB','Space','Escape','Enter','Shift','Backspace','Tab',
                 'ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End','PageUp','PageDown'])
  aliases.set(k.toLowerCase(),k);
for (const k of ['Up','Down','Left','Right']) aliases.set(k.toLowerCase(),'Arrow'+k);
'zero one two three four five six seven eight nine'.split(' ').forEach((k,i)=>aliases.set(k,String(i)));
for (const [k,v] of Object.entries({
  ' ':'Space',spacebar:'Space',esc:'Escape',return:'Enter',bksp:'Backspace',
  pgup:'PageUp',pgdn:'PageDown',lshift:'Shift',rshift:'Shift',
  shiftleft:'Shift',shiftright:'Shift',leftshift:'Shift',rightshift:'Shift',
  lmb:'LB',rmb:'RB',mmb:'MB',mouseleft:'LB',mouseright:'RB',mousemiddle:'MB',
  semicolon:';',equal:'=',equals:'=',comma:',',minus:'-',period:'.',slash:'/',
  backquote:'`',grave:'`',bracketleft:'[',backslash:'\\',bracketright:']',quote:"'",apostrophe:"'",
})) aliases.set(k,v);
const shiftKeys = new Set([...letters,...digits,...buttons.keys(),
  'Shift','Space','ArrowUp','ArrowDown','ArrowLeft','ArrowRight']);

export function gameSlices(parts, wheel=0) {
  if (!Array.isArray(parts) || parts.length>6 || !Number.isInteger(wheel) || Math.abs(wheel)>120)
    return null;
  const slices=[];
  for (const part of parts) {
    if (!Array.isArray(part)) return null;
    const row=new Set();
    for (const token of part) {
      if (typeof token!=='string' || /[^\x00-\x7f]/.test(token)) return null;
      const key=aliases.get(token.toLowerCase());
      if (!key) return null;
      row.add(key);
    }
    if (row.has('Shift')) {
      if ([...row].some(k=>!shiftKeys.has(k))) return null;
      row.delete('Shift');
      slices.push(['Shift',...row]);
    } else slices.push([...row]);
  }
  const all=new Set(slices.flat());
  if (all.has('Tab') && (all.size!==1 || wheel)) return null;
  return slices;
}
const unsafe = 'a[href],form,input,textarea,select,[contenteditable],iframe';
const clamp = (n, size) => Math.max(0, Math.min(size - 1, Math.round(n)));

export async function perform(page, request) {
  if (request.url) {
    await page.goto(request.url, {timeout:45000});
    await page.snapshot();
  }
  const view = await page.evaluate(() => ({
    w:innerWidth, h:innerHeight, origin:location.origin,
    editing:!!document.activeElement?.closest('form,input,textarea,select,[contenteditable],iframe,a[href]'),
    password:!!document.querySelector('input[type=password]')
  }));
  if (view.password || view.editing || view.origin !== request.origin)
    throw Error('页面已跳转、出现密码框或焦点进入表单，已停止');
  let [x,y] = request.cursor || [view.w/2,view.h/2];
  const applied = [], ignored = [];
  const action = request.action || {};
  const move = async (px,py) => {
    x = clamp(px,view.w); y = clamp(py,view.h);
    await page.mouse.move(x,y,{label:'Move game pointer'});
  };
  const checkPoint = async ([px,py]=[x,y]) => {
    const ok = await page.evaluate(({x,y,unsafe,origin}) => {
      if (location.origin !== origin || document.querySelector("input[type=password]")) return false;
      const el = document.elementFromPoint(x,y);
      return el && !el.closest(unsafe);
    }, {x:px,y:py,unsafe,origin:request.origin});
    if (!ok) throw Error('目标不在可操作的游戏区域');
  };
  if (action.point) {
    const position = ([u,v]) => [u*view.w/1000,v*view.h/1000];
    await move(...position(action.point));
    await checkPoint();
    if (action.end) {
      const start = [x,y], end = position(action.end);
      await page.mouse.down();
      try {
        for(let i=1;i<=12;i++)
          await move(start[0]+(end[0]-start[0])*i/12,start[1]+(end[1]-start[1])*i/12);
      } finally { await page.mouse.up(); }
      applied.push('drag');
    } else {
      await page.mouse.click(x,y,{label:'Click game target'});
      applied.push('LB');
    }
  } else {
    const {dx=0,dy=0,wheel=0} = action.mouse || {};
    const start=[x,y];
    if (![dx,dy].every(n=>Number.isInteger(n) && Math.abs(n)<=10000))
      throw Error('Invalid pointer data');
    const parts=action.keys_33ms===undefined?[]:action.keys_33ms;
    const keys=gameSlices(parts,wheel);
    if (!keys) {
      // Never strip a modifier and then accidentally execute the rest of a shortcut.
      ignored.push(...(Array.isArray(parts) ? parts.flat().slice(0,36) : ['invalid_keys']));
      if (!ignored.length) ignored.push('invalid_input');
    } else {
      x=clamp(x+dx,view.w); y=clamp(y+dy,view.h);
      applied.push(...await gameInput(page,{keys,wheel,sequence:action.sequence,
        clickOnly:action.clickOnly},start,[x,y],async(point)=>{
        await checkPoint(point);
        const safe=await page.evaluate(unsafe=>!document.activeElement?.closest(unsafe),unsafe);
        if (!safe) throw Error('键盘焦点已离开游戏');
      }));
    }
  }
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() =>
    requestAnimationFrame(() => resolve(true)))));
  const state = await page.evaluate(() => {
    const hud = document.body.innerText.trim().slice(0,600);
    const points = [...document.querySelectorAll('canvas,button,[role=button],[draggable=true],[aria-label]')]
      .filter(el => el.clientWidth && el.clientHeight).slice(0,20).map(el=>{
        const b = el.getBoundingClientRect();
        const name = el.getAttribute('aria-label') || el.innerText || el.tagName;
        return [name.trim().slice(0,32),...[b.x,b.y,b.width,b.height].map((v,i)=>
          Math.round(v*1000/(i%2 ? innerHeight : innerWidth)))];
      });
    // Visual anchors for absolute gestures: observable DOM boxes and compact
    // solid regions on a 2D canvas. No reads of game scripts or hidden state.
    const targets = points.map(([name,x,y,w,h]) => [name, Math.round(x+w/2), Math.round(y+h/2)]);
    for (const c of [...document.querySelectorAll('canvas')].slice(0,3)) {
      const b = c.getBoundingClientRect();
      if (!b.width || !b.height) continue;
      const preview = document.createElement('canvas');
      preview.width=160; preview.height=100;
      const ctx = preview.getContext('2d');
      let rgb;
      try {
        ctx.drawImage(c,0,0,160,100);
        rgb=ctx.getImageData(0,0,160,100).data;
      } catch { continue; }
      const seen = new Uint8Array(16000);
      for(let n=0;n<16000 && targets.length<32;n++){
        if(seen[n] || rgb[4*n+3]<200) continue;
        const open=[n];
        seen[n]=1;
        let count=0,x=0,y=0;
        while(open.length){
          const i=open.pop();
          x+=i%160; y+=Math.floor(i/160); count++;
          for(const j of [i-160,i+160,i-1,i+1]){
            if(j<0 || j>=16000 || seen[j] || Math.abs(i%160-j%160)>1) continue;
            if([0,1,2,3].some(k=>Math.abs(rgb[j*4+k]-rgb[n*4+k])>10)) continue;
            open.push(j); seen[j]=1;
          }
        }
        if(count>=15 && count<1600){
          targets.push(['rgb('+rgb.slice(4*n,4*n+3).join(',')+')',
            Math.round((b.x+(x/count+.5)*b.width/160)*1000/innerWidth),
            Math.round((b.y+(y/count+.5)*b.height/100)*1000/innerHeight)]);
        }
      }
    }
    // Only visible, unobscured CSS grid cells. Never read game variables or data attributes.
    const grids=[];
    for(const g of [...document.querySelectorAll('main,section,div')].slice(0,240)){
      if(!['grid','inline-grid'].includes(getComputedStyle(g).display) ||
         g.children.length<4 || g.children.length>100)continue;
      const cells=[],colors=[];
      for(const c of g.children){
        const b=c.getBoundingClientRect(), x=b.x+b.width/2,y=b.y+b.height/2;
        if(b.width<8 || b.height<8 || !c.contains(document.elementFromPoint(x,y)) ||
           !c.checkVisibility({opacityProperty:true,visibilityProperty:true}))continue;
        const style=getComputedStyle(c);
        const color=[style.backgroundColor,style.outlineColor,style.outlineWidth,style.borderTopColor].join('/');
        if(!colors.includes(color))colors.push(color);
        const text=c.innerText.trim().slice(0,6);
        cells.push([Math.round(x*1000/innerWidth),Math.round(y*1000/innerHeight),colors.indexOf(color),text]);
      }
      if(cells.length!==g.children.length)continue;
      const xs=[...new Set(cells.map(c=>c[0]))].sort((a,b)=>a-b);
      const ys=[...new Set(cells.map(c=>c[1]))].sort((a,b)=>a-b);
      if(xs.length<2||ys.length<2||xs.length*ys.length!==cells.length)continue;
      const rows=ys.map(y=>xs.map(x=>cells.find(c=>c[0]===x&&c[1]===y)).map(c=>c?(c[3]||String.fromCharCode(65+c[2])):'?'));
      grids.push({xs,ys,rows});
      break;
    }
    return {hud, points, targets, grids, origin:location.origin, viewport:[innerWidth,innerHeight],
      blocked:!!document.querySelector('input[type=password]')};
  });
  if (state.origin !== request.origin || state.blocked) throw Error('页面发生跳转或要求登录');
  await page.screenshot({path:request.frame});
  return {...state,cursor:[x,y],applied,ignored};
}

// A single down frame is a click at the destination. A continuous hold can
// begin or end inside the packet. Never join separate clicks into one drag.
function dragSpan(slices) {
  for (let first=0; first+1<slices.length; first++) {
    for (const button of buttons.keys()) {
      if (!slices[first].includes(button)) continue;
      let end=first+1;
      while (end<slices.length && slices[end].includes(button)) end++;
      if (end-first>=2) return {first,end};
    }
  }
  return null;
}

// One executor for independent game pages, co-op and single-player inference.
export async function gameInput(page, cmd, start, end, check = async()=>{}) {
  const slices=gameSlices(cmd.keys,cmd.wheel);
  if (!slices || ![...start,...end].every(Number.isFinite))
    throw Error('Invalid game input');
  if (cmd.clickOnly && (cmd.wheel || slices.some(row=>row.some(k=>k!=='LB'))))
    throw Error('Invalid menu input');
  const [x,y]=start, [nx,ny]=end;
  const moving=x!==nx || y!==ny;
  const span=moving && !cmd.sequence && !cmd.clickOnly && dragSpan(slices);
  const held=new Set(), applied=[];
  let point=start;
  async function move(px,py) {
    point=[Math.round(px),Math.round(py)];
    await page.mouse.move(...point,{label:'Lumine2'});
  }
  async function change(key,down) {
    const input=buttons.has(key)?page.mouse:page.keyboard;
    const param=buttons.has(key)?{button:buttons.get(key)}:key;
    if (down) {
      await check(point);
      held.add(key); // Also release if the browser accepted down but its reply failed.
      await input.down(param);
      applied.push(key);
    } else {
      await input.up(param);
      held.delete(key);
    }
  }
  if (span) {
    await check(end);
    await move(x,y);
  } else if (moving || cmd.wheel || slices.some(row=>row.some(k=>buttons.has(k)))) {
    await move(nx,ny);
  }
  if (moving) applied.push('move');
  if (cmd.wheel) {
    await check(point);
    await page.mouse.wheel(0,-100*cmd.wheel);
    applied.push('wheel');
  }
  if (!slices.some(row=>row.length)) return applied;
  let failure;
  try {
    for (const [i,slice] of slices.entries()) {
      for (const key of [...held].reverse())
        if (cmd.sequence || !slice.includes(key)) await change(key,false);
      for (const key of slice) if (!held.has(key)) await change(key,true);
      if (span && i>=span.first && i<span.end) {
        const t=(i+1-span.first)/(span.end-span.first);
        const px=Math.round(x+(nx-x)*t), py=Math.round(y+(ny-y)*t);
        await check([px,py]);
        await move(px,py);
      }
      // Leading empty slots and gaps between taps are part of the prediction.
      await page.evaluate(()=>new Promise(r=>setTimeout(()=>r(true),33)));
    }
  } catch (error) {
    failure=error;
  } finally {
    for (const key of [...held].reverse()) {
      try { await change(key,false); }
      catch (error) { failure ??= error; }
    }
  }
  if (failure) throw failure;
  return applied;
}
