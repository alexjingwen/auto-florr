const name="AutoPlay-49",entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name),p=task.page("p1");
const {gameInput}=await import(cfg.engine);
const request=async body=>{
 const r=await fetch(cfg.url,{method:"POST",body:JSON.stringify(body)});
 if(!r.ok)throw Error('test '+r.status);
 return r.json();
};
/*RASTER*/
const state=()=>p.evaluate(()=>Object.fromEntries(["status","method","score"].map(s=>[s,document.getElementById(s)?.textContent])));
for(const [i,job] of cfg.jobs.entries()){
 let start0;
 for(const actor of cfg.actors){
 const u=cfg.url+"/"+job.page+(cfg.actors.length>1&&job.kind==='dock'?'?seed='+i:'');
 await p.goto(u);await p.snapshot();
 if(await p.url()!==u)throw Error("unexpected page");
 if(job.kind==="chess")await p.waitForFunction(()=>document.getElementById("status").textContent==="ready");
 const [w,h]=await p.evaluate(()=>{
   window.testTrace=[];
   for(const type of ['pointerdown','pointermove','pointerup','pointercancel']){
     addEventListener(type,e=>{if(e.type!=='pointermove'||e.buttons)window.testTrace.push(e.type);},true)
   }
   return [innerWidth,innerHeight]
 });
 let start=[1+Math.floor(Math.random()*(w-3)),1+Math.floor(Math.random()*(h-3))];
 start0??=start;start=start0;
 await p.mouse.move(...start,{label:'Initialize random game cursor'});
 const before=await state();
 let after=before,inputs=[];
 for(let step=0;step<2;step++){
  await raster();
  const cmd=await request({op:'infer',actor,i,step,start});
  const end=[start[0]+cmd.dx,start[1]+cmd.dy];
  if(end[0]<0||end[0]>=w||end[1]<0||end[1]>=h)throw Error('invalid prediction');
  const sent=await gameInput(p,cmd,start,end);
  inputs.push(sent);start=end;
  after=await state();
  if((after.status && !["ready","selected"].includes(after.status))||Number(after.score)>Number(before.score))break;
 }
 const events=await p.evaluate(()=>window.testTrace);
 await request({op:'event',actor,kind:job.kind,i,before,after,inputs,events});
}
}
console.log("finished",cfg.jobs.length);
