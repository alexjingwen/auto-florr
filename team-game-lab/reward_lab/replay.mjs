const name = 'AutoPlay-MultiVision29';
const entry = (await listTaskSpaces()).find(s => s.name === name);
if (entry && entry.ownership !== "agent") throw Error("task control changed");
const task = entry ? await useTaskSpace(name) : await createTaskSpace(name);
const p = task.page("p1");
const fs = await import("node:fs/promises");
const {createHash} = await import("node:crypto");
const {gameInput} = await import(cfg.module);
const url = cfg.url+"/arena.html";
await p.goto(url);
console.log((await p.snapshot()).slice(0,200));
if(await p.url()!==url) throw Error("wrong test page");
console.log(await p.evaluate(()=>[innerWidth,innerHeight]));
for(const [i,item] of cfg.cases.entries()){
 if (i<cfg.start) continue;
 const {scene,title,seed,icon} = item.scenario;
 const start=await p.evaluate(s=>window.setup(s),{scene,title,seed,icon});
 await p.mouse.move(...start,{label:'Initialize random game pointer'});
 const pixels = await p.evaluate(()=>window.arm());
 const digest=createHash('sha256').update(Buffer.from(pixels,"base64")).digest("hex");
 if (digest!==item.digest)throw Error('test image mismatch '+i+' '+digest);
 const r=await fetch(cfg.url+"/"+cfg.token,{method:"POST",body:String(i)});
 if(!r.ok) throw Error('replay '+r.status);
 const commands=await r.json();
 const bounds=await p.evaluate(()=>[innerWidth,innerHeight]);
 const batch=[];
 for (const [j,[tag,cmd]] of Object.entries(commands).entries()){
   if(j){
     await p.mouse.move(...start,{label:'Restore initial game pointer'});
     const frame=await p.evaluate(()=>window.arm());
     if (frame!==pixels)throw Error('different input across models');
   }
   const end=cmd?[start[0]+cmd.dx,start[1]+cmd.dy]:[...start];
   let status=cmd?"valid":"invalid",err="";
   if(end.some((v,j)=>v<0||v>=bounds[j]))status="outside";
   if(await p.url()!==url)throw Error("game changed");
   if(status==="valid"){
     try{
       await gameInput(p,cmd,start,end);
       if(cmd.wheel)await p.waitForFunction(()=>events.some(e=>e.name==='wheel'),undefined,{timeout:1500});
     }catch(e){status="error";err=String(e).slice(0,160)}
   }
   const receipt=await p.evaluate(()=>window.receipt());
   batch.push({id:item.id,scenario:item.scenario,tag,cmd,status,err,receipt,digest});
 }
 await fs.appendFile(cfg.log,JSON.stringify(batch)+"\n");
 if(i%8===7||i+1===cfg.cases.length) console.log(i+1,scene);
}
