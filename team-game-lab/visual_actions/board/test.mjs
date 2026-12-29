import { Chess } from "chess.js";
import { Round, algebraic } from "./ui.mjs";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const puzzles = JSON.parse(readFileSync("puzzles.json"));
const role = { p: "兵", r: "车", n: "马", b: "象", q: "后" };
const color = { w: "白", b: "黑" };
const pair = (q) => ({
  from: q.slice(0, 2),
  to: q.slice(2, 4),
  promotion: q[4],
});
const pos = (square) => [
  ("abcdefgh".indexOf(square[0]) + 0.5) * 72,
  (8.5 - Number(square[1])) * 72,
];
const groups = new Map(),
  positions = new Set(),
  goals = new Set(),
  fromSet = new Set(),
  toSet = new Set(),
  turns = { w: 0, b: 0 };
assert.equal(puzzles.length, 520);
for (const [i, p] of puzzles.entries()) {
  assert.equal(p.split, i < 380 ? "train" : i < 440 ? "validation" : "test");
  if (groups.has(p.group)) assert.equal(p.split, groups.get(p.group));
  groups.set(p.group, p.split);
  const position = p.fen.split(" ")[0];
  assert(!positions.has(position));
  positions.add(position);
  const chess = new Chess();
  for (const move of p.history) chess.move(pair(move));
  assert.equal(chess.fen(), p.fen);
  assert(!chess.isGameOver());
  const { from, to } = pair(p.move);
  const a = chess.get(from),
    b = chess.get(to);
  assert(a && b && a.color !== b.color && a.color === chess.turn());
  assert(a.type !== "k" && b.type !== "k");
  for (const target of [a, b])
    assert.equal(
      chess
        .board()
        .flat()
        .filter((c) => c?.type === target.type && c.color === target.color)
        .length,
      1,
    );
  assert.equal(
    p.goal,
    color[a.color] + role[a.type] + "吃" + color[b.color] + role[b.type],
  );
  goals.add(p.goal);
  fromSet.add(from);
  toSet.add(to);
  turns[chess.turn()]++;
  const wrong = chess
    .moves({ verbose: true })
    .find((m) => m.lan !== p.move && !m.promotion);
  if (wrong) {
    const game = new Round(p);
    game.down(...pos(wrong.from));
    game.up(...pos(wrong.to));
    assert.equal(game.status, "wrong");
    assert.equal(game.game.fen(), wrong.after);
  }
  const action = chess.move(pair(p.move));
  assert(action.captured && !action.promotion && !action.isEnPassant());
  assert.equal(chess.fen(), p.nextFen);
  assert.equal(algebraic(...pos(from)), from);
  assert.equal(algebraic(...pos(to)), to);
  for (const method of ["click", "drag"]) {
    const round = new Round(p);
    round.down(...pos(from));
    if (method === "click") {
      round.up(...pos(from));
      assert.equal(round.status, "selected");
      assert.equal(round.game.fen(), p.fen);
      round.down(...pos(to));
    }
    round.up(...pos(to));
    assert.equal(round.status, "success");
    assert.equal(round.method, method);
    assert.equal(round.game.fen(), p.nextFen);
  }
  const invalid = new Round(p);
  invalid.down(...pos(to));
  invalid.up(...pos(from));
  assert.equal(invalid.status, "invalid");
  assert.equal(invalid.game.fen(), p.fen);
}
console.log({
  groups: groups.size,
  uniquePositions: positions.size,
  uniqueGoals: goals.size,
  uniqueSources: fromSet.size,
  uniqueTargets: toSet.size,
  turns,
  clicks: puzzles.length,
  drags: puzzles.length,
});
