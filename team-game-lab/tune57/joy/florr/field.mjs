// The launcher prepends AutoPlay's role/space resolver and a per-run loopback token.
// No script, click or verification handler is injected into the game.
const {gameInput}=await import(data.engine);
async function rpc(k,op,extra={}) {
  const r=await fetch(data.endpoint,{method:'POST',body:JSON.stringify({k,op,...extra}),
                                     signal:AbortSignal.timeout(6000)});
  if(!r.ok) throw Error('bridge');
  return await r.json();
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function role([k,space]) {
  if(space.ownership!=='user') throw Error('busy');
  const task=await claimTaskSpace(space.id);
  let manual=false,page,identity=null,url=null,cursor=null,seq=0,rev=0,ongoing=null,halt=false;
  async function inspect(point=null,ownership=false) {
    if(halt) throw Error('cancelled');
    if(ownership) {
      const current=(await listTaskSpaces()).find(s=>s.id===space.id);
      if(!current || current.ownership!=='agent' || current.name!==space.name ||
         current.profileId!==space.profileId || (await task.pages()).length!==1)
        throw Error('ownership');
      const now=await page.url();
      if(new URL(now).origin!=='https://florr.io' || (url && url!==now)) throw Error('page');
      url=now;
    }
    const result=await page.evaluate(p=>{
      if(location.origin!=='https://florr.io' || document.readyState!=='complete' ||
         document.activeElement?.matches('input,textarea,select,[contenteditable=true]') ||
         document.querySelector('input[type=password]')) return null;
      const visible=e=>{
        const r=e.getBoundingClientRect(),css=getComputedStyle(e);
        return r.width>1 && r.height>1 && css.visibility!=='hidden' && css.display!=='none';
      };
      // The battle HUD includes an unfocused, empty chat input. The original
      // active-element check above and canvas hit test below still apply.
      const blocking=e=>visible(e) && !(e.matches('input.textInput[type=text]') &&
           !e.value && e!==document.activeElement);
      if(Array.from(document.querySelectorAll('iframe,dialog,[role=dialog],[aria-modal=true],input,textarea,select,[contenteditable=true]')).some(blocking)) return null;
      const fields=Array.from(document.querySelectorAll('canvas')).filter(e=>{
        const r=e.getBoundingClientRect();
        return visible(e) && r.width>=.9*innerWidth && r.height>=.9*innerHeight;
      });
      if(fields.length!==1) return null;
      if(p && (p.some((x,i)=>!Number.isInteger(x)||x<0||x>=[innerWidth,innerHeight][i]) ||
         document.elementFromPoint(...p)!==fields[0])) return null;
      return [performance.timeOrigin,innerWidth,innerHeight,fields[0].width,fields[0].height];
    },point);
    if(!result) throw Error('verification_or_nonfield');
    const stamp=JSON.stringify(result);
    if(identity && identity!==stamp) throw Error('document_changed');
    identity=stamp;
    return result.slice(1,3);
  }

  async function run({ticket,cmd,start,end},ready) {
    const t=performance.now(), held=new Map();
    let count=0,ok=false,cancelled=false;
    const valid=async()=>{
      if(halt || !(await rpc(k,'guard',{ticket,page:identity})).allow){
        cancelled=true;
        throw Error('cancelled');
      }
    };
    const check=async point=>{await inspect(point);await valid()};
    function guarded(input) {
      const tag=(param)=>JSON.stringify(param);
      return {
        async down(param) {
          held.set(tag(param),[input,param]);
          await input.down(param);
          ready();
        },
        async up(param) {
          await input.up(param);
          held.delete(tag(param));
        }
      };
    }
    const proxy={
      mouse:{
        ...guarded(page.mouse),
        async move(x,y,opts) {
          await check([x,y]);
          await page.mouse.move(x,y,opts);
          cursor=[x,y];
          if(x===end[0] && y===end[1]) ready();
        }
      },keyboard:guarded(page.keyboard),
      async evaluate(fn) {
        // Keep the native 33 ms slices. A cancellation during a hold must take
        // the executor's finally/release path, even if no more keys go down.
        await page.evaluate(fn);
        await valid();
      }
    };
    try {
      await inspect(end,true);
      await valid();
      const applied=await gameInput(proxy,cmd,start,end,check);
      count=applied.length;
      ok=count>0;
    } catch (e) {
      if(!cancelled) halt=true;
    } finally {
      // Only key-up can be retried after a missing transport acknowledgment.
      for(const [id,[input,param]] of held) {
        try {await input.up(param);held.delete(id)} catch {halt=true}
      }
      const ack=await rpc(k,'ack',{ticket,ok,count,releaseCount:held.size,
        released:!held.size,cursor,cancelled,native_ms:performance.now()-t});
      if(ack.stop) halt=true;
    }
  }

  try {
    page=task.page('p1');
    await page.snapshot();
    while(!halt) {
      const t=performance.now(),size=await inspect(null,true);
      const pointer=cursor,record=JSON.stringify(pointer);
      const at=Date.now(),capturingDuringInput=Boolean(ongoing);
      await page.screenshot({path:data.paths[k]});
      const capture_ms=Date.now()-at;
      await inspect();
      const answer=await rpc(k,'frame',{page:identity,seq:++seq,size,rev,at,capture_ms,
                         cursor:pointer,capturingDuringInput,stable:record===JSON.stringify(cursor)});
      if(answer.stop) { manual=/afk|verification|captcha/.test(answer.stop); break; }
      if(answer.mode) data.mode=answer.mode;
      if(answer.ticket) {
        if(ongoing) await ongoing;
        if(halt || answer.ticket!==rev+1) throw Error('ticket');
        rev=answer.ticket;
        // Start the overlapped screenshot only after a real move/down. A
        // pending dispatch is not a valid new cursor or evidence of progress.
        let ready;
        const started=new Promise(resolve=>{ready=resolve});
        ongoing=run(answer,ready).catch(()=>{halt=true}).finally(()=>{ready();ongoing=null});
        if(answer.menu || data.mode==='serial') await ongoing;
        else await started;
      }
      await wait(Math.max(0,data.period-(performance.now()-t)));
    }
  } catch (e) {
    halt=true;
    const reason=['verification_or_nonfield','ownership','page','document_changed','ticket'].includes(e.message) ? e.message : 'browser_error';
    try {await rpc(k,'stop',{reason})} catch {}
  } finally {
    halt=true;
    if(ongoing) await ongoing;
    const s=(await listTaskSpaces()).find(s=>s.id===space.id);
    if(s?.ownership==='agent' && s.profileId===space.profileId && s.name===space.name)
      if(manual) await task.handOff(); else await task.finish({keep:['p1']});
  }
}
if(entries.some(([,s])=>s.ownership!=='user')) throw Error('space busy');
const outcomes=await Promise.allSettled(entries.map(role));
console.log('FIELD_RESULT '+JSON.stringify(outcomes.map(x=>x.status)));
if(outcomes.some(x=>x.status!=='fulfilled')) throw Error('space failed');
