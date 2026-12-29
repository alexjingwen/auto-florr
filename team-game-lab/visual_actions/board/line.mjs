// Fixed, legal middlegame reached in a seeded random rollout. From here,
// enumerate only unique-piece captures and retain the longest line ending in mate.
import { Chess } from "chess.js";
import { readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const prefix =
  "h2h3 a7a6 f2f3 d7d5 b1a3 c8h3 b2b4 h3g2 b4b5 g2f3 h1h5 f3e4 h5h4 e4c2 h4h7 a6b5 a1b1 a8a6 a3b5 h8h7 d1c2 b8d7 f1h3 h7h3 b5c7 d8c7 e2e4 a6a2 b1b7 d5e4 c2e4 a2d2 g1h3 g7g5 h3g5 c7a5 e4c6 f8g7 b7d7 a5e5 e1f1 g7h6".split(
    " ",
  );
const names = { p: "兵", n: "马", b: "象", r: "车", q: "后" };
const colors = { w: "白", b: "黑" };
const key = (fen) => fen.split(" ")[0];
const puzzles = JSON.parse(
  readFileSync(new URL("./puzzles.json", import.meta.url)),
);
const used = new Set(puzzles.flatMap((p) => [key(p.fen), key(p.nextFen)]));
const game = new Chess();
for (const move of prefix) {
  assert(!game.isGameOver());
  assert.equal(game.move(move).lan, move);
}
let best = [];
function visit(path) {
  const fen = game.fen();
  if (used.has(key(fen))) return;
  if (game.isCheckmate() && path.length > best.length) best = path;
  if (path.length >= 6 || game.isGameOver()) return;
  const counts = {};
  for (const p of game.board().flat().filter(Boolean)) {
    const k = p.color + p.type;
    counts[k] = (counts[k] || 0) + 1;
  }
  for (const m of game.moves({ verbose: true })) {
    const side = m.color,
      other = side === "w" ? "b" : "w";
    if (!names[m.piece] || !names[m.captured] || m.isEnPassant() || m.promotion)
      continue;
    if (counts[side + m.piece] !== 1 || counts[other + m.captured] !== 1)
      continue;
    const goal =
      colors[side] + names[m.piece] + "吃" + colors[other] + names[m.captured];
    const history = prefix.concat(path.map((step) => step.move));
    game.move(m);
    const step = {
      history,
      fen,
      goal,
      move: m.lan,
      nextFen: game.fen(),
      san: m.san,
      checkmate: game.isCheckmate(),
    };
    visit([...path, step]);
    game.undo();
  }
}
visit([]);
assert(best.length >= 4 && best.at(-1).checkmate);
for (const step of best) {
  const replay = new Chess();
  for (const m of step.history) replay.move(m);
  assert.equal(replay.fen(), step.fen);
  assert.equal(replay.move(step.move).san, step.san);
  assert.equal(replay.fen(), step.nextFen);
  assert.equal(replay.isCheckmate(), step.checkmate);
}
writeFileSync(
  new URL("./line.json", import.meta.url),
  JSON.stringify(best, null, 2) + "\n",
);
console.log(best.map((step) => [step.goal, step.san]));
