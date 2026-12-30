// Offline labels only. Reuse the exact training arena layout, including its rounding.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { runInNewContext } from 'node:vm';
const page = readFileSync(new URL('../panel_lab/panels.html', import.meta.url), 'utf8');
if (createHash('sha256').update(page).digest('hex') !==
    '7f1b3b0049f0a61168e456104dbfa39c92e504bbc7899e0903498229d129269c')
  throw Error('Review arena layout and hit semantics before relabelling');
const layout = runInNewContext(`(params,innerWidth,innerHeight)=>{
  const document={},board={};
  ${page.slice(page.indexOf('const games='),page.indexOf('function build()'))}
  ${page.slice(page.indexOf('board.width=innerWidth'),page.indexOf('  held=pressed=null'))}
  return {goal, tiles, k};
}`);
for (const batch of process.argv.slice(2)) {
  const varied = /batch4$|challenge$/.test(batch);
  const receipts = readFileSync(join(batch,'scores.jsonl'),'utf8').trim().split('\n');
  for (const line of receipts) {
    const r=JSON.parse(line);
    const [game,seed,i]=r.key.split('-');
    const {goal,tiles,k}=layout(new URLSearchParams({game,seed,i,variant:varied?'varied':''}),r.w,r.h);
    const bounds=t=>[Math.ceil(k*(t.x-t.w/2)),Math.ceil(k*(t.y-t.h/2)),
                     Math.floor(k*(t.x+t.w/2)),Math.floor(k*(t.y+t.h/2))];
    const target=tiles.find(t=>t.word===goal);
    const box=target?bounds(target):null;
    const x=r.x+r.cmd.dx, y=r.y+r.cmd.dy;
    const hit=Boolean(r.sent && box && x>=box[0] && y>=box[1] && x<=box[2] && y<=box[3]);
    if (r.goal!==goal || Boolean(target)===r.negative || hit!==r.hit ||
        Number(r.after.score)-Number(r.before.score)!==Number(hit)) throw Error(r.key);
    console.log(JSON.stringify({key:r.key,game,box,others:tiles.filter(t=>t!==target).map(bounds),
      origin:[r.x,r.y],sent:r.sent,hit,point:r.sent?[x,y]:null,batch:batch.split('/').pop()}));
  }
}
