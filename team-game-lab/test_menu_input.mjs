import assert from 'node:assert/strict';
import {gameInput, perform} from './ego/adaptive.mjs';

const events=[];
const page={
  mouse:{move:(x,y)=>events.push([x,y]),down:()=>events.push('down'),up:()=>events.push('up')},
  evaluate:()=>{}
};
const send=options=>gameInput(page,{clickOnly:true,...options},[3,5],[42,17]);
const multi=[['LB'],[],['LB']];
for (const options of [{keys:multi},{keys:[['LB','LB']]},{keys:[['RB']]},
                       {keys:[['LB'],['LB']],sequence:true},{keys:[],wheel:1}]) {
  await assert.rejects(send(options),/单次左键/);
  assert.deepEqual(events,[]);
}
await send({keys:[['LB'],['LB']]});
assert.deepEqual(events.splice(0),[[42,17],'down','up']);
await send({keys:[]});
assert.deepEqual(events.splice(0),[[42,17]]);
await send({keys:multi,clickOnly:false});
assert.deepEqual(events.splice(0),[[42,17],'down','up','down','up']);

// An observation-only turn must not move the cursor even after resizing.
for (const cursor of [undefined, [999, 300]]) {
  const origin='https://game.example';
  const results=[{origin,w:401,h:201},true,{origin,hud:'Score 8'}];
  const result=await perform({
    evaluate:()=>results.shift(), screenshot:()=>{},
    get mouse(){ assert.fail('Unexpected mouse activity'); },
    get keyboard(){ assert.fail('Unexpected keyboard activity'); }
  },{origin,cursor,action:{}});
  assert.deepEqual(result.applied,[]);
  assert.equal(result.hud,'Score 8');
}
