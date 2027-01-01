// Pure in-memory fixtures. Import the native AutoPlay executor, never its browser.
import assert from 'node:assert/strict';
import test from 'node:test';
import {readFile} from 'node:fs/promises';
import {existsSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
const source=await readFile(new URL('field.mjs',import.meta.url),'utf8');
const AsyncFunction=Object.getPrototypeOf(async()=>{}).constructor;
const fn=new AsyncFunction('data','entries','claimTaskSpace','listTaskSpaces','fetch','console',source);
const local=process.env.AUTOPLAY_APP ? pathToFileURL(resolve(process.env.AUTOPLAY_APP,'ego/adaptive.mjs')) : null;
const engine=[local,new URL('../../ego/adaptive.mjs',import.meta.url),
                  new URL('../../../../AutoPlay/ego/adaptive.mjs',import.meta.url)]
             .find(url=>url && existsSync(url)).href;
async function run(kind) {
  const calls=[];
  let claimed=false,inspectN=0,guards=0,frames=0;
  const entry={id:'owned-task',name:'Duo B',profileId:'owned-B',ownership:'user'};
  function allowed() {
    return kind!=='cancel' || guards<4;
  }
  const input={
    async down(key){calls.push('down');if(kind==='lost') throw Error('ack lost')},
    async up(key){calls.push('up')},
    async move(){calls.push('move')}
  };
  const page={snapshot:async()=>{},
    url:async()=>kind==='foreign'?'https://example.invalid/':'https://florr.io/',
    mouse:input,keyboard:input,
    evaluate:async fn=>{
      if(fn.toString().includes('performance.timeOrigin')) {
        inspectN++;
        if(kind==='blocked') return null;
        return [kind==='navigate' && inspectN>2 ? 2 : 1,1384,853,1384,853];
      }
      calls.push('tick');
      return true;
    },
    screenshot:async()=>{calls.push('capture')}
  };
  const task={
    page:label=>{assert.equal(label,'p1');return page},
    pages:async()=>[page],finish:async({keep})=>{
      assert.deepEqual(keep,['p1']);
      claimed=false;
      calls.push('finish');
    }
  };
  const fetch=async(url,{body})=>{
    const d=JSON.parse(body);
    assert.equal(d.k,'B');
    let reply={};
    if(d.op==='frame') {
      frames++;
      reply=frames===1 && kind!=='probe' ? {
        ticket:1,start:[5,5],end:[6,6],cmd:{dx:1,dy:1,keys:Array.from({length:6},()=>['Space'])}
      } : {stop:'done'};
    } else if(d.op==='guard') {
      guards++;
      reply={allow:allowed()};
    } else if(d.op==='ack'){
      calls.push(d.ok?'ok':'fail');
      assert.equal(d.released,true);
    } else if(d.op==='stop') {
      calls.push(d.reason);
    }
    return {ok:true,json:async()=>reply};
  };
  await fn({engine,endpoint:'mock',mode:'serial',period:1,paths:{B:'memory'}},[['B',entry]],
    async id=>{assert.equal(id,entry.id);claimed=true;return task},
    async()=>[{...entry,ownership:claimed?'agent':'user'}],fetch,{log(){}});
  assert.equal(claimed,false);
  assert.equal(calls.at(-1),'finish');
  return calls;
}
test('no input on non-field, page change, probe, foreign origin',async()=>{
  for(const name of ['blocked','navigate','probe','foreign']){
    const calls=await run(name);
    assert(!calls.some(x=>['down','move','up','tick'].includes(x)));
  }
});
test('native six slices and exactly one press',async()=>{
  const calls=await run('normal');
  assert.deepEqual(calls,['capture','move','down',...Array(6).fill('tick'),'up','ok','capture','finish']);
});
test('lost down acknowledgment releases without retry',async()=>{
  assert.deepEqual(await run('lost'),['capture','move','down','up','fail','finish']);
});
test('cancel after one native tick releases immediately',async()=>{
  assert.deepEqual(await run('cancel'),['capture','move','down','tick','up','fail','capture','finish']);
});
