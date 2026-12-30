const name="AutoPlay-HitRegion42";
const entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name),p=task.page("p1");
const {gameInput}=await import(cfg.engine);
async function request(body){
 const r=await fetch(cfg.url,{method:"POST",body:JSON.stringify(body)});
 if(!r.ok)throw Error('replay failed '+r.status);
 return r.json();
}
let seed=42;
const rand=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
for(let i=0;i<cfg.n;i++){
 const url=cfg.url+"/"+i;
 await p.goto(url);
 await p.snapshot();
 if(await p.url()!==url)throw Error("unexpected page");
 const [w,h]=await p.evaluate(()=>[innerWidth,innerHeight]);
 const start=[1+Math.floor(rand()*(w-3)),1+Math.floor(rand()*(h-3))];
 await p.screenshot({path:cfg.dir+"/frame.png"});
 const actions=await request({op:'infer',i,start});
 let count=0;
 for(const [model,b] of Object.entries(actions)){
   await p.mouse.move(...start,{label:"Reset paired trial pointer"});
   if(b){
     const end=[Math.min(w-1,Math.max(0,start[0]+b.dx)),Math.min(h-1,Math.max(0,start[1]+b.dy))];
     await gameInput(p,b,start,end);
   }
   const clicks=await p.evaluate(()=>window.receipts);
   await request({op:'result',i,model,start,events:clicks.slice(count),sent:!!b});
   count=clicks.length;
 }
 if(i%10===9||i+1===cfg.n)console.log('pairs',i+1);
}
