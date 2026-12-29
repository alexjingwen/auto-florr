const name = 'AutoPlay-MultiVision29';
const entry = (await listTaskSpaces()).find(s=>s.name===name);
if (entry && entry.ownership!=='agent') throw Error('control changed');
const task = entry ? await useTaskSpace(name) : await createTaskSpace(name);
const p=task.page('p1');
const fs=await import('node:fs/promises');
await p.goto(cfg.url);
console.log(await p.snapshot());
if(await p.url()!==cfg.url)throw Error('wrong page');
const bounds=await p.evaluate(()=>[innerWidth,innerHeight]);
console.log(bounds);
if(bounds.join(',')!=='1396,865')throw Error('unexpected size for offline scoring');
for (const {scene,title,seed,icon} of cfg.scenes){
 const frame=await p.evaluate(s=>{window.setup(s);return window.arm()}, {scene,title,seed,icon});
 await fs.writeFile(cfg.dir+"/"+seed+".png", Buffer.from(frame,"base64"),{flag:"wx"});
}
console.log("frames",cfg.scenes.length);
