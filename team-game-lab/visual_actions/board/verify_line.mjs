// Verification is entirely downstream from the browser and the policy.
import { readFileSync } from "node:fs";
import { Chess } from "chess.js";
import assert from "node:assert/strict";
const line = JSON.parse(readFileSync(new URL("./line.json", import.meta.url)));
const original = new Set(
  JSON.parse(readFileSync(new URL("./puzzles.json", import.meta.url))).map(
    (p) => p.fen.split(" ")[0],
  ),
);
const pair = (move) => ({
  from: move.slice(0, 2),
  to: move.slice(2, 4),
  promotion: move[4],
});
const symbols = { q: "后", r: "车", b: "象", n: "马", p: "兵" };
const names = { w: "白", b: "黑" };
assert(line.length >= 3);
const trial = new Chess();
for (const m of line[0].history) trial.move(pair(m));
for (const p of line) {
  assert.equal(trial.fen(), p.fen);
  assert(!original.has(p.fen.split(" ")[0]));
  const pieces = trial.board().flat().filter(Boolean);
  const goal = [p.move.slice(0, 2), p.move.slice(2, 4)]
    .map((square) => {
      const t = trial.get(square);
      assert(t && symbols[t.type]);
      assert.equal(
        pieces.filter((u) => t.type === u.type && u.color === t.color).length,
        1,
      );
      return names[t.color] + symbols[t.type];
    })
    .join("吃");
  assert.equal(p.goal, goal);
  const m = trial.move(pair(p.move));
  assert(m.captured && !m.promotion && !m.isEnPassant());
  assert.equal(p.nextFen, trial.fen());
}
assert(trial.isCheckmate());
console.log("Verified line length", line.length);
if (process.argv[2]) {
  const log = readFileSync(process.argv[2], "utf8")
    .trim()
    .split("\n")
    .map((l) => JSON.parse(l));
  assert(
    log.every(
      (r) => ["click", "drag"].includes(r.how) && r.renderer === "line",
    ),
  );
  for (const how of ["drag", "click"]) {
    const run = log.filter((r) => r.how === how);
    const game = new Chess(line[0].fen);
    let ok = 0;
    assert(run.length > 0 && run.length <= line.length);
    for (const [i, row] of run.entries()) {
      assert.equal(row.i, i);
      assert.equal(row.goal, line[i].goal);
      assert.equal(row.before.fen, game.fen());
      assert.equal(row.before.status, "ready");
      const success =
        row.sent &&
        row.after.method === how &&
        row.after.status === "success" &&
        row.after.fen === line[i].nextFen;
      assert.equal(row.hit, success);
      if (!success) {
        assert.equal(i, run.length - 1);
        break;
      }
      game.move(pair(line[i].move));
      ok++;
    }
    console.log(
      JSON.stringify({
        how,
        ok,
        attempts: run.length,
        mate: game.isCheckmate(),
      }),
    );
    if (!game.isCheckmate()) process.exitCode = 1;
  }
}
