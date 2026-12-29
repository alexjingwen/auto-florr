const name = "AutoPlay-MultiVision29";
const entry = (await listTaskSpaces()).find((s) => s.name === name);
if (entry && entry.ownership !== "agent")
  throw Error("Not owned: " + entry.ownership);
const space = entry ? await useTaskSpace(name) : await createTaskSpace(name);
const p = space.page("p1");
let call = async (req) => {
  const r = await fetch(cfg.root + "/" + cfg.token, {
    method: "POST",
    body: JSON.stringify(req),
  });
  if (!r.ok) throw Error("Local policy " + r.status);
  return r.json();
};
for (const [game, n, seed] of cfg.games) {
  const arena = ["star", "switch", "orchard", "harbor"].includes(game);
  const url =
    cfg.root +
    "/" +
    (arena ? "arena.html?game=" + game + "&seed=" + seed : game + ".html");
  async function open() {
    await p.goto(url);
    await p.snapshot();
    if ((await p.url()) !== url) throw Error("Unexpected game");
  }
  await open();
  const [w, h] = await p.evaluate(() => [innerWidth, innerHeight]);
  const status = () =>
    p.evaluate(
      (g) => ({
        score: Number(
          document.querySelector(g === "mine" ? "#safe" : "#score").textContent,
        ),
        ended:
          g === "mine"
            ? !!document.querySelector("#msg").textContent
            : g === "target"
              ? !Number(document.querySelector("#time").textContent)
              : false,
      }),
      game,
    );
  let x = Math.floor(w * 0.5),
    y = Math.floor(h * 0.5),
    wins = 0,
    episode = 0;
  for (let i = 0; i < n; i++) {
    let before = await status();
    if (before.ended || (game === "dock" && before.score === 8)) {
      await open();
      before = await status();
      episode++;
    }
    if (!i) {
      x = 1 + Math.floor(Math.random() * (w - 3));
      y = 1 + Math.floor(Math.random() * (h - 3));
      await p.mouse.move(x, y, { label: "Vary initial pointer" });
    }
    const key = game + "-" + seed + "-" + i;
    await p.screenshot({ path: cfg.dir + "/" + key + ".png" });
    const a = await call({ op: "observe", key, game, x, y, w, h });
    let sent = false;
    const move = async (u, v, steps) => {
      const x0 = x,
        y0 = y;
      if (![u, v].every(Number.isInteger) || u < 1 || v < 1 || u >= w || v >= h)
        throw Error("invalid displacement");
      for (let j = 1; j <= steps; j++)
        await p.mouse.move(
          Math.round(x0 + ((u - x0) * j) / steps),
          Math.round(y0 + ((v - y0) * j) / steps),
          { label: "Follow predicted motion" },
        );
      x = u;
      y = v;
    };
    if (a.act) {
      if (a.drag) {
        await move(x + a.dx, y + a.dy, 1);
        await p.mouse.down();
        try {
          await move(x + a.drag[0], y + a.drag[1], 4);
        } finally {
          await p.mouse.up();
        }
      } else {
        x += a.dx;
        y += a.dy;
        if (
          !Number.isInteger(x) ||
          !Number.isInteger(y) ||
          x < 0 ||
          y < 0 ||
          x >= w ||
          y >= h
        )
          throw Error("invalid click");
        await p.mouse.click(x, y, { label: "Select predicted target" });
      }
      sent = true;
    }
    const after = await status();
    if (after.score === before.score + 1) wins++;
    await call({ op: "result", key, game, before, after, episode, sent });
    if (arena && i + 1 < n) await p.keyboard.press("n");
    if (i % 20 === 19 || i === n - 1)
      console.log("progress", game, i + 1, wins);
  }
}
