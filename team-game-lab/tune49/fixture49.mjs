const name="AutoPlay-49",entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name),p=task.page("p1");
const {gameInput}=await import(cfg.engine);
const request=async body=>{
 const r=await fetch(cfg.url,{method:"POST",body:JSON.stringify(body)});
 if(!r.ok)throw Error('test '+r.status);
 return r.json();
};
const {writeFile}=await import("node:fs/promises");
for(const [i,job] of cfg.jobs.entries()){
 const u=cfg.url+"/"+job.page;
 if(!u.startsWith("http://127.0.0.1:"))throw Error("loopback only");
 await p.goto(u);await p.snapshot();
 if(await p.url()!==u)throw Error("unexpected page");
 await p.waitForFunction(()=>document.querySelector("canvas")?.dataset.ready==="yes");
 const [w,h,png]=await p.evaluate(()=>{
   window.testTrace=[];
   for(const type of ['pointerdown','pointermove','pointerup','pointercancel']){
     addEventListener(type,e=>{if(e.type!=='pointermove'||e.buttons)window.testTrace.push([e.type,e.clientX,e.clientY,e.button,e.isTrusted]);},true)
   }
   const c=document.querySelector("canvas");
   if(innerWidth<c.width||innerHeight<c.height) throw Error("cropped viewport");
   return [c.width,c.height,c.toDataURL("image/png").split(",")[1]]
 });
 await writeFile(cfg.frame,Buffer.from(png,"base64"),{mode:0o600});
 for(const [j,init] of job.starts.entries())for(const actor of cfg.actors){
   let start=init,inputs=[],invalid=false;
   await p.mouse.move(...start,{label:'Initialize replay cursor'});
   await p.evaluate(()=>{window.testTrace=[]});
   for(let step=0;step<2;step++){
     const cmd=await request({op:'infer',actor,i,j,step,start});
     if(!cmd){invalid=true;break;}
     const end=[start[0]+cmd.dx,start[1]+cmd.dy];
     if(end[0]<0||end[0]>=w||end[1]<0||end[1]>=h){invalid=true;break;}
     inputs.push(await gameInput(p,cmd,start,end));start=end;
     if(await p.evaluate(()=>window.testTrace.some(e=>e[0]==='pointerup'))) break;
   }
   const events=await p.evaluate(()=>window.testTrace);
   await request({op:'event',actor,i,j,init,inputs,events,invalid});
 }
}
console.log("checked",cfg.jobs.length);
