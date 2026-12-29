import assert from 'node:assert/strict';
import test from 'node:test';
import {gameInput,gameSlices,perform} from './ego/adaptive.mjs';

function mockPage() {
  const events=[];
  const log=(...args)=>{events.push(args)};
  const mouse={
    move:async(x,y)=>log('move',x,y), wheel:async(x,y)=>log('wheel',x,y),
    down:async({button})=>log('down',button), up:async({button})=>log('up',button),
  };
  const keyboard={down:async k=>log('down',k),up:async k=>log('up',k)};
  const page={mouse,keyboard,events,screenshot:async()=>{},
    evaluate:async fn=>{
      const source=String(fn);
      if (source.includes('setTimeout')) {
        assert.match(source,/,33\)/);
        log('tick');
      } else if (source.includes('w:innerWidth')) {
        return {w:400,h:300,origin:'http://local'};
      } else if (source.includes('const hud')) {
        return {origin:'http://local'};
      }
      return true;
    }};
  return page;
}

test('mid-packet drag starts where the pointer is and ends before release',async()=>{
  for (const [k,name] of [['LMB','left'],['RB','right'],['MMB','middle']]) {
    const p=mockPage();
    await gameInput(p,{keys:[[],[],[k],[k],[k],[]]},[10,20],[70,50]);
    assert.deepEqual(p.events,[
      ['move',10,20],['tick'],['tick'],['down',name],['move',30,30],
      ['tick'],['move',50,40],['tick'],['move',70,50],['tick'],['up',name],['tick'],
    ]);
  }
});

test('one frame click and a verified menu hold both press at the destination',async()=>{
  for (const cmd of [{keys:[[],['LB'],[]]},{keys:[['LB'],['LB'],['LB']],clickOnly:true}]) {
    const p=mockPage();
    await gameInput(p,cmd,[15,20],[44,56]);
    assert.deepEqual(p.events.filter(([op])=>op!=='tick'),
      [['move',44,56],['down','left'],['up','left']]);
  }
});

test('six-frame holds preserve gaps, simultaneous keys, aliases and shift order',async()=>{
  const p=mockPage();
  const result=await gameInput(p,{keys:[[],['KeyW','LSHIFT'],['Shift','w','D'],
    ['RightShift','W'],[],['Spacebar']]},[1,2],[1,2]);
  assert.deepEqual(result,['Shift','w','d','Space']);
  assert.deepEqual(p.events,[['tick'],['down','Shift'],['down','w'],['tick'],
    ['down','d'],['tick'],['up','d'],['tick'],['up','w'],['up','Shift'],
    ['tick'],['down','Space'],['tick'],['up','Space']]);
});

test('independent mouse taps, wheel and sequence taps stay separate',async()=>{
  const p=mockPage();
  const result=await gameInput(p,{keys:[['LB'],[],['LB'],[],['RB'],['MB']],wheel:-2},[10,25],[31,55]);
  assert.deepEqual(result,['move','wheel','LB','LB','RB','MB']);
  assert.deepEqual(p.events.slice(0,3),[['move',31,55],['wheel',0,200],['down','left']]);
  assert.equal(p.events.filter(e=>e[0]==='move').length,1);
  assert.deepEqual(await gameInput(p,{keys:[['w'],['W']],sequence:true},[1,1],[1,1]),['w','w']);
  assert.deepEqual(await gameInput(p,{keys:[[],[],[],[],[],[]]},[1,1],[1,1]),[]);
});

test('blocked shortcuts cannot leak a letter, a mouse click or a wheel action',async()=>{
  for (const keys of [
    [['Ctrl','w']],[['Meta','q']],[['Alt','Tab']],[['Shift','Escape']],
    [['Tab'],['Enter']],[['Shift','Backspace']],[['LCTRL','LB']],[['F5']],
    [['Delete']],[['__proto__']],[['Space'],['LB'],['F11']],['w'],Array(7).fill(['W']),
  ]) {
    const p=mockPage();
    await assert.rejects(gameInput(p,{keys,wheel:1},[0,0],[1,2]),/Invalid game input/);
    const report=await perform(p,{origin:'http://local',cursor:[42,43],
      action:{mouse:{dx:18,dy:-4,wheel:1},keys_33ms:keys}});
    assert.deepEqual(report.cursor,[42,43]);
    assert.deepEqual(report.applied,[]);
    assert.ok(report.ignored.length);
    assert.deepEqual(p.events,[]);
  }
  assert.deepEqual(gameSlices([['Tab']]),[['Tab']]);
  assert.equal(gameSlices([['Tab']],1),null);
  await assert.rejects(gameInput(mockPage(),{keys:[['Tab']],clickOnly:true},[0,0],[1,1]),/Invalid menu/);
});

test('perform uses the same alias and drag execution path',async()=>{
  const p=mockPage();
  const r=await perform(p,{origin:'http://local',cursor:[1,2],
    action:{keys_33ms:[['Three'],['LMB'],['LB'],[],['Semicolon'],['Return']],mouse:{dx:20,dy:8}}});
  assert.deepEqual(r.applied,['move','3','LB',';','Enter']);
  assert.deepEqual(r.cursor,[21,10]);
  assert.deepEqual(p.events.filter(([k])=>k==='move'),[['move',1,2],['move',11,6],['move',21,10]]);
});

test('failures during drag or button down release every potentially held input',async()=>{
  for (const fail of ['movement','down','guard']) {
    const p=mockPage();
    const down=p.mouse.down,move=p.mouse.move;
    p.mouse.down=async b=>{await down(b);if(fail==='down')throw Error('down')};
    p.mouse.move=async (x,y)=>{await move(x,y);if(fail==='movement'&&x>0)throw Error('movement')};
    const guard=async ([x])=>{if(fail==='guard'&&x===15)throw Error('guard')};
    const held=['Shift','s','LB'];
    await assert.rejects(gameInput(p,{keys:[held,held]},[0,0],[30,40],guard),new RegExp(fail));
    assert.deepEqual(p.events.slice(-3),[['up','left'],['up','s'],['up','Shift']]);
  }
});

test('a failed release does not prevent remaining releases',async()=>{
  const p=mockPage();
  p.mouse.up=async()=>{throw Error('release')};
  await assert.rejects(gameInput(p,{keys:[['Shift','w','MB']]},[1,1],[1,1]),/release/);
  assert.deepEqual(p.events.slice(-2),[['up','w'],['up','Shift']]);
});
