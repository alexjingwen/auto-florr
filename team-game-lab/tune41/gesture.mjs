const task=await createTaskSpace("AutoPlay-ConditionalGesture41"),p=task.page("p1");
const {gameInput}=await import(cfg.engine);
async function request(body){
 const r=await fetch(cfg.url,{method:"POST",body:JSON.stringify(body)});
 if(!r.ok)throw Error('replay failed '+r.status);
 return r.json();
}
for(let i=0;i<cfg.n;i++){
 const url=cfg.url+"/"+i;
 await p.goto(url);
 await p.snapshot();
 if(await p.url()!==url)throw Error("unexpected page");
 const [w,h]=await p.evaluate(()=>[innerWidth,innerHeight]);
 const start=[1+Math.floor(Math.random()*(w-3)),1+Math.floor(Math.random()*(h-3))];
 await p.mouse.move(...start,{label:"Randomize initial pointer"});
 await p.screenshot({path:cfg.dir+"/frame.png"});
 const a=await request({op:'infer',i,start});
 let position=start;
 if(a.cmd){
   const b=a.cmd,end=[Math.min(w-1,Math.max(0,start[0]+b.dx)),Math.min(h-1,Math.max(0,start[1]+b.dy))];
   position=end;
   await gameInput(p,b,start,end);
 }
 const events=await p.evaluate(()=>window.receipts);
 await request({op:'result',i,events,sent:!!a.cmd,end:position});
 if(i%10===9||i+1===cfg.n)console.log('replay',i+1);
}
