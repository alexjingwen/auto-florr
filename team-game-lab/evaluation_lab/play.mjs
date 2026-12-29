const name="AutoPlay-MultiVision29";
const entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name);
const p=task.page("p1");
const fs=await import("node:fs/promises");
const {gameInput}=await import(cfg.module);
const url=cfg.url+"/arena.html";
await p.goto(url);
console.log((await p.snapshot()).slice(0,200));
if(await p.url()!==url)throw Error('wrong page');
for(const [i,scenario] of cfg.cases.entries()){
 if(i<cfg.start) continue;
 const {scene,title,seed,icon}=scenario;
 const start=await p.evaluate(s=>window.setup(s),{scene,title,seed,icon});
 await p.mouse.move(...start,{label:'Initialize random game pointer'});
 const pixels=await p.evaluate(()=>window.arm());
 let cmd=scenario.cmd,ms=0;
 if(cfg.mode!=="transport"){
   await fs.writeFile(cfg.dir+"/"+i+".png",Buffer.from(pixels,"base64"));
   const r=await fetch(cfg.url+"/"+cfg.token,{method:"POST",body:String(i)});
   if(!r.ok)throw Error("inference failed: "+r.status);
   ({cmd,ms}=await r.json());
 }
 const bounds=await p.evaluate(()=>[innerWidth,innerHeight]);
 const end=cmd?[start[0]+cmd.dx,start[1]+cmd.dy]:[...start];
 let status=cmd?"valid":"invalid",applied=[],err="";
 if(end.some((v,j)=>v<0||v>=bounds[j]))status="outside";
 if(await p.url()!==url)throw Error("game changed");
 if(status==="valid"){
   try{
     applied=await gameInput(p,cmd,start,end);
     if(cmd.wheel)await p.waitForFunction(()=>events.some(e=>e.name==='wheel'),undefined,{timeout:1500});
   }catch(e){status="error";err=String(e).slice(0,160)}
 }
 const receipt=await p.evaluate(()=>window.receipt());
 const row={scenario,cmd,ms,status,applied,err,receipt};
 await fs.appendFile(cfg.dir+"/events.jsonl",JSON.stringify(row)+"\n");
 if(i%8===7||i+1===cfg.cases.length)console.log(i+1,scene,status,ms);
}
