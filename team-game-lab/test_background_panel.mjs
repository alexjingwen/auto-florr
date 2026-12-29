import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

// Exercise the shared panel and its real event handler without a browser or server.
class Element {
  constructor(tag) {
    this.tag=tag;
    this.dataset={};
    this.children=[];
  }
  append(...items) {
    for (const item of items) {
      item.parent=this;
      this.children.push(item);
    }
  }
  add(option) { this.value ??= option.value; }
  setAttribute(name,value) { this[name]=value; }
  replaceChildren(...items) { this.children=[]; this.append(...items); }
  addEventListener(type,handler) { this[type]=handler; }
  closest(selector) {
    if (selector==='button' ? this.tag==='button' : this.dataset.game) return this;
    return this.parent?.closest(selector);
  }
  find(test) {
    if (test(this)) return this;
    for (const child of this.children) {
      const match=child.find(test);
      if (match) return match;
    }
  }
}

const root=new Element('div'), window={}, posts=[];
let startReply;
runInNewContext(readFileSync(new URL('./web/background.js',import.meta.url),'utf8'),{
  window,document:{createElement:tag=>new Element(tag)},
  Option:class {constructor(text,value){this.value=String(value);}},
  fetch:async (url,options)=>{
    assert.equal(url,'/api/background');
    posts.push(JSON.parse(options.body));
    if (posts.at(-1).action==='retry' && startReply) return startReply;
    return {json:async()=>({ok:true})};
  }
});
const update=window.backgroundPanel(root);
const games=[{id:'minecraft',name:'Minecraft'},{id:'dock',name:'Dock'}];
const job={game:'minecraft',id:'previous',roles:3,steps:4,state:'stopped',rounds:9,inputs:42};
const render=(...jobs)=>update({games,jobs,limit:1});
const row=id=>root.find(e=>e.dataset.game===id);
const action=(name,id='minecraft')=>row(id).find(e=>e.dataset.action===name);
const click=target=>root.click({target});
render();
assert.equal(action('retry'),undefined);
render(job);
assert.equal(action('retry').textContent,'续跑');
assert.equal(action('start').textContent,'新开');
assert.equal(action('retry','dock'),undefined);
await click(action('expand'));
render(job);
assert.ok(row('minecraft').find(e=>e.textContent?.includes('9 局 · 42 次输入')));
row('minecraft').find(e=>e.tag==='select').value='2';
await click(action('retry'));
await click(action('start'));
assert.deepEqual(posts.map(p=>[p.action,p.id,p.game]),[
  ['retry','previous','minecraft'],['start','previous','minecraft']
]);
assert.equal(posts[1].roles,2);
render(job,{game:'dock',roles:1,state:'running',id:'other'});
assert.equal(action('retry').disabled,true);
await click(action('retry'));
assert.equal(posts.length,2);
render({...job,id:'new',state:'waiting'});
assert.equal(action('retry'),undefined);
await click(action('stop'));
assert.equal(posts[2].id,'new');

// Both windows can cancel a slow Minecraft launch, even with no active jobs.
const stopAll=root.find(e=>e.dataset.action==='stopAll');
update({games,jobs:[job],limit:1,mcStarting:true});
assert.equal(action('retry').disabled,true);
assert.equal(stopAll.disabled,false);
render(job);
assert.equal(stopAll.disabled,true);
let finish;
startReply=new Promise(resolve=>{finish=resolve;});
const launching=click(action('retry'));
assert.equal(stopAll.disabled,false);
await click(stopAll);
assert.equal(posts.at(-1).action,'stopAll');
finish({json:async()=>({ok:false,error:'stale'})});
await launching;
assert.equal(root.children.find(e=>e.className==='bg-error').textContent,'');
