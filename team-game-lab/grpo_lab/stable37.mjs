 // 先验证原始图像、目标词和指针不变。确定性空动作在相同帧上复用。
 const still=c=>c && !c.dx&&!c.dy&&!c.wheel&&!c.keys.some(a=>a.length);
 let observations=1;
 if(still(commands.rl_cold)||still(commands.ref_cold)){
   const sameFrame=await p.evaluate(async ()=>{
     const initial=window.arm();
     await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
     const receipt=window.receipt();
     if(receipt.events.length) throw Error("unexpected interaction while idle");
     const latest=window.arm();
     if(initial!==latest) throw Error("changed while idle");
     return latest;
   });
   if(sameFrame!==pixels||await p.url()!==url) throw Error("changed before recovery");
   observations++;
 }
 const batch=[];
 const memo=new Map();
