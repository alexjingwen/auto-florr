const name="AutoPlay-Action43";
const entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name),p=task.page("p1");
const {gameInput,gameSlices}=await import(cfg.engine);
const {readFile}=await import("node:fs/promises");
const {createHash}=await import("node:crypto");
const request=async body=>{
 const r=await fetch(cfg.url,{method:"POST",body:JSON.stringify(body)});
 if(!r.ok)throw Error("game test "+r.status);
 return r.json();
};
const state=()=>p.evaluate(()=>{
 const text=id=>document.getElementById(id)?.textContent;
 const cells=Array.from(document.querySelectorAll('#grid .c'));
 return {score:Number(text('lit')??text('score')??text('safe')??0),
   cur:cells.findIndex(c=>c.classList.contains('cur')),msg:text('msg'),status:text('status'),
   lit:cells.flatMap((c,i)=>c.classList.contains('on')?[i]:[]),word:text('goal')};
});
const gap=s=>Math.min(...s.lit.map(x=>Math.abs(x%5-s.cur%5)+Math.abs(Math.floor(x/5)-Math.floor(s.cur/5))));
for(let i=0;i<cfg.plans.length;i++){
 const r=cfg.plans[i],g=r.game;
 if(cfg.only && cfg.only!==g)continue;
 const url=cfg.url+"/"+i+"?game="+g+"&i="+r.stage+"&seed="+r.seed;
 const load=async()=>{
   await p.goto(url);await p.snapshot();
   if(await p.url()!==url)throw Error("Unexpected page");
   await p.screenshot({path:cfg.frame});
   return createHash('sha256').update(await readFile(cfg.frame)).digest('hex');
 };
 let z=r.seed^0xb793ad;
 const rand=()=>((z=(Math.imul(z,1664525)+1013904223)>>>0)/4294967296);
 let origin,initial,digest;
 for(const model of cfg.tags){
   const image=await load();
   const [w,h]=await p.evaluate(()=>[innerWidth,innerHeight]);
   const before=await state();
   if(!origin){
     origin=[1+Math.floor(rand()*(w-3)),1+Math.floor(rand()*(h-3))];
     initial=before;
     await request({op:'pin'});
     digest=image;
   }
   if(JSON.stringify(before)!==JSON.stringify(initial))throw Error("Initial state changed");
   let diff=null;
   if(image!==digest){
     diff=await request({op:'compare'});
     if(diff.maximum>1||diff.fraction>=.001)throw Error('Different initial scene '+i+JSON.stringify(diff));
   }
   let start=origin,after=before;
   const steps=[];
   await p.mouse.move(...start,{label:'Reset paired game trial'});
   for(let j=0;j<(r.wait?1:2);j++){
     if(j)await p.screenshot({path:cfg.frame});
     const actions=await request({op:"infer",i,start,word:before.word});
     const {cmd,status}=actions[model];
     let result=status;
     if(status==='input'){
       const end=[start[0]+cmd.dx,start[1]+cmd.dy];
       if(!gameSlices(cmd.keys,cmd.wheel)||end[0]<0||end[1]<0||end[0]>=w||end[1]>=h)result='invalid';
       else {
         await gameInput(p,cmd,start,end);
         start=end;
         after=await state();
         const point=g==='lights'?after.score<before.score:after.score>before.score;
         const progress=g==='lights'&&after.score===before.score&&gap(after)<gap(before);
         result=r.wait?'misfire':point?'score':progress?'progress':'other';
       }
     }
     if(r.wait&&status==='idle')result='wait';
     steps.push(result);
     if(['score','invalid'].includes(result)||(after.msg&&after.msg!==before.msg)||['wrong','miss'].includes(after.status))break;
   }
   const result=steps.at(-1)==='idle' && steps.includes('other')?'other':steps.at(-1);
   await request({op:'event',i,game:g,model,result,steps,diff,wait:r.wait,digest,before,after});
 }
 if((i+1)%8===0)console.log('games',i+1);
}
