const name = "AutoPlay-MultiVision29";
const entry = (await listTaskSpaces()).find((s) => s.name === name);
if (entry && entry.ownership !== "agent") throw Error("Space unavailable");
const space = entry ? await useTaskSpace(name) : await createTaskSpace(name);
const p = space.page("p1");
const call = async (req) => {
  const r = await fetch(cfg.root + "/" + cfg.token, {
    method: "POST",
    body: JSON.stringify(req),
  });
  if (!r.ok) throw Error("offline policy " + r.status);
  return r.json();
};
for (const [game, n, start, method] of cfg.games) {
  const url =
    cfg.root +
    (cfg.ground ? "/ground" : "") +
    "/index.html?i=" +
    start +
    (cfg.line ? "&line=1" : "");
  await p.goto(url);
  await p.snapshot();
  await p.waitForFunction(
    () => document.querySelector("#status")?.textContent === "ready",
    undefined,
    { timeout: 10000 },
  );
  if ((await p.url()) !== url) throw Error("wrong page");
  const [w, h, dpr] = await p.evaluate(() => [
    innerWidth,
    innerHeight,
    devicePixelRatio,
  ]);
  let x = Math.floor(Math.random() * (w - 5)) + 2,
    y = Math.floor(Math.random() * (h - 5)) + 2;
  await p.mouse.move(x, y, { label: "Vary initial pointer" });
  let successes = 0;
  const read = () =>
    p.evaluate(() =>
      Object.fromEntries(
        ["fen", "method", "status"].map((k) => [
          k,
          document.getElementById(k).textContent,
        ]),
      ),
    );
  for (let i = start; i < start + n; i++) {
    const t = Date.now(),
      key = "chess-" + i + "-" + (method === "click" ? 1 : 0);
    const before = await read();
    if (before.status !== "ready") throw Error("Board not ready");
    if (cfg.ground) {
      await p.screenshot({ path: cfg.dir + "/" + key + ".png" });
    } else {
      const png = await p.evaluate(() =>
        document.getElementById("board").toDataURL("image/png"),
      );
      await (
        await import("node:fs/promises")
      ).writeFile(
        cfg.dir + "/" + key + ".png",
        Buffer.from(png.split(",")[1], "base64"),
      );
    }
    const t1 = Date.now();
    const how = method === "alternate" ? (i % 2 ? "click" : "drag") : method;
    const a = await call({ op: "observe", game, key, i, x, y, w, h, how });
    const t2 = Date.now();
    let sent = false;
    if (a.act && a.drag) {
      const u = x + a.dx,
        v = y + a.dy,
        b = u + a.drag[0],
        c = v + a.drag[1];
      if (
        [u, v, b, c].every(Number.isInteger) &&
        Math.min(u, v, b, c) >= 0 &&
        u < w &&
        b < w &&
        v < h &&
        c < h
      ) {
        if (how === "drag") {
          await p.mouse.move(u, v, { label: "Approach predicted piece" });
          await p.mouse.down();
          try {
            await p.mouse.move(
              Math.round((u + b) / 2),
              Math.round((v + c) / 2),
              { label: "Drag selected chess piece" },
            );
            await p.mouse.move(b, c, { label: "Reach predicted destination" });
            if (cfg.ground)
              await p.evaluate(
                () =>
                  new Promise((resolve) =>
                    requestAnimationFrame(() =>
                      requestAnimationFrame(() => resolve(true)),
                    ),
                  ),
              );
          } finally {
            await p.mouse.up();
          }
        } else {
          await p.mouse.click(u, v, { label: "Select predicted chess piece" });
          await p.mouse.click(b, c, { label: "Select predicted destination" });
        }
        x = b;
        y = c;
        sent = true;
      }
    }
    if (cfg.ground && sent)
      await p.waitForFunction(
        () => document.querySelector("#settled").textContent === "1",
        undefined,
        { timeout: 4000 },
      );
    const after = await read();
    await call({
      op: "result",
      key,
      game,
      before,
      after,
      sent,
      times: [t1 - t, t2 - t1, Date.now() - t2],
    });
    if (after.status === "success") successes++;
    if (cfg.line) {
      const fs = await import("node:fs/promises");
      const frame = await p.evaluate(() =>
        document.getElementById("board").toDataURL("image/png"),
      );
      await fs.writeFile(
        cfg.dir + "/" + key + "-after.png",
        Buffer.from(frame.split(",")[1], "base64"),
      );
      if (after.status !== "success") break;
    }
    if (i + 1 < start + n) await p.keyboard.press("n");
  }
  console.log("chess", method, n, successes);
}
