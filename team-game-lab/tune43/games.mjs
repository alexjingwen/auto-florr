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
 const url=cfg.url+"/"+i+"?game="+g+"&i="+r.stage+"&seed="+r.seed;
 const load=async()=>{
   await p.goto(url);await p.snapshot();
   if(await p.url()!==url)throw Error("Unexpected page");
   await p.screenshot({path:cfg.frame});
   return createHash('sha256').update(await readFile(cfg.frame)).digest('hex');
 };
 const digest=await load();
 const [w,h]=await p.evaluate(()=>[innerWidth,innerHeight]);
 let z=r.seed^0xb793ad;
 const rand=()=>((z=(Math.imul(z,1664525)+1013904223)>>>0)/4294967296);
 const start=[1+Math.floor(rand()*(w-3)),1+Math.floor(rand()*(h-3))];
 const before=await state();
 const actions=await request({op:"infer",i,start,word:before.word});
 for(const model of cfg.tags){
   const {cmd,status}=actions[model];
   let diff=null,result=status,after=before,sent=false,verified=true;
   if(status==='input'){
     const end=[start[0]+cmd.dx,start[1]+cmd.dy];
     if(!gameSlices(cmd.keys,cmd.wheel)||end[0]<0||end[1]<0||end[0]>=w||end[1]>=h) result='invalid';
     else {
       verified=(await load())===digest;
       if(!verified){
         diff=await request({op:'compare'});
         verified=diff.maximum<=1 && diff.fraction<0.001 && JSON.stringify(before)===JSON.stringify(await state());
         if(!verified)throw Error('Different starting frame '+i+JSON.stringify(diff));
       }
       await p.mouse.move(...start,{label:'Reset paired game trial'});
       await gameInput(p,cmd,start,end);
       sent=true;
       after=await state();
       const point=g==='lights'?after.score<before.score:after.score>before.score;
       const progress=g==='lights'&&after.score===before.score&&gap(after)<gap(before);
       result=r.wait?'misfire':point?'score':progress?'progress':'other';
     }
   }
   if(r.wait&&status==='idle')result='wait';
   await request({op:'event',i,game:g,model,result,sent,verified,diff,wait:r.wait,digest,before,after});
 }
 if((i+1)%7===0)console.log('games',i+1);
}
