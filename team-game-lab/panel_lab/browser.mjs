const name = "AutoPlay-MultiVision29";
const entry = (await listTaskSpaces()).find((s) => s.name === name);
if (entry && entry.ownership !== "agent")
  throw Error("Space no longer controlled");
const task = entry ? await useTaskSpace(name) : await createTaskSpace(name);
const p = task.page("p1");
const fs = await import("node:fs/promises");
const call = async (req) => {
  const r = await fetch(cfg.url + "/" + cfg.token, {
    method: "POST",
    body: JSON.stringify(req),
  });
  if (!r.ok) throw Error("Local policy " + r.status);
  return r.json();
};
for (const [game, n, seed, start=0] of cfg.games) {
  const page = game === "post" ? "post" : game === "orbit" ? "orbit" : game === "studio" ? "studio" : game === "harbor" ? "harbor" :
    ["forge","fleet","raid","cabinet"].includes(game) ? "panels" :
    game === "festival" ? "festival" : "arena";
  const url = cfg.url + "/" + page + ".html?game=" + game + "&seed=" + seed + "&i=" + start + (cfg.variant ? "&variant=" + cfg.variant : "");
  await p.goto(url);
  await p.snapshot();
  if ((await p.url()) !== url) throw Error("Wrong page");
  let [w, h] = await p.evaluate(() => [innerWidth, innerHeight]);
  // Match the random initial pointer across model comparisons. Subsequent
  // pointer locations follow each policy's actual actions.
  let state = (seed ^ 0x7e71c0de) >>> 0;
  const randomUnit = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
  let x = 2 + Math.floor(randomUnit() * (w - 5)),
    y = 2 + Math.floor(randomUnit() * (h - 5));
  await p.mouse.move(x, y, { label: "Vary initial pointer" });
  const status = () =>
    p.evaluate(() =>
      Object.fromEntries(
        ["round", "score", "method", "status", "goal"].map((k) => [
          k,
          document.getElementById(k).textContent,
        ]),
      ),
    );
  let sentCount = 0;
  for (let i = start; i < n; i++) {
    const before = await status();
    if (+before.round !== i || before.status !== "ready")
      throw Error("Unexpected game state");
    const key = game + "-" + seed + "-" + i;
    const pixels = await p.evaluate(() => {
      const board=document.getElementById("board");
      return {data:board.toDataURL("image/png"),width:board.width,height:board.height};
    });
    w=pixels.width;
    h=pixels.height;
    if(x>=w || y>=h){
      x=2+Math.floor(randomUnit()*(w-5));
      y=2+Math.floor(randomUnit()*(h-5));
      await p.mouse.move(x,y,{label:"Reset pointer after resize"});
    }
    await fs.writeFile(
      cfg.dir + "/" + key + ".png",
      Buffer.from(pixels.data.split(",")[1], "base64"),
    );
    const a = await call({
      op: "observe",
      game,
      key,
      i,
      x,
      y,
      w,
      h,
      goal: before.goal,
    });
    let sent = false;
    if (a.act) {
      const u = x + a.dx,
        v = y + a.dy,
        b = u + (a.drag?.[0] ?? 0),
        c = v + (a.drag?.[1] ?? 0);
      if (
        [u, v, b, c].every(Number.isInteger) &&
        Math.min(u, v, b, c) >= 0 &&
        u < w &&
        b < w &&
        v < h &&
        c < h
      ) {
        if (cfg.engine) {
          const { gameInput } = await import(cfg.engine);
          if (a.drag)
            await p.mouse.move(u, v, { label: "Approach predicted ship" });
          const slices = a.drag
            ? [[], ["LB"], ["LB"], ["LB"], [], []]
            : [["LB"], []];
          await gameInput(p, { keys: slices }, a.drag ? [u, v] : [x, y], [
            b,
            c,
          ]);
        } else {
          if (a.drag) {
            await p.mouse.move(u, v, { label: "Approach selected ship" });
            await p.mouse.down();
            try {
              await p.mouse.move(
                Math.round((u + b) / 2),
                Math.round((v + c) / 2),
                { label: "Drag selected ship" },
              );
              await p.mouse.move(b, c, {
                label: "Reach predicted destination",
              });
            } finally {
              await p.mouse.up();
            }
          } else await p.mouse.click(u, v, { label: "Select predicted label" });
        }
        x = b;
        y = c;
        sent = true;
        sentCount++;
      }
    }
    const after = await status();
    await call({ op: "result", key, before, after, sent });
    if (i + 1 < n) await p.keyboard.press("n");
  }
  console.log(game, n, sentCount, (await status()).score);
}
