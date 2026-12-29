import { Chess } from "chess.js";
import { writeFileSync, renameSync } from "node:fs";
const names = { p: "兵", n: "马", b: "象", r: "车", q: "后", k: "王" };
const color = { w: "白", b: "黑" };
let state = 975319;
const rand = () =>
  (state = (Math.imul(1664525, state) + 1013904223) >>> 0) / 4294967296;
function pick(arr) {
  return arr[Math.floor(rand() * arr.length)];
}
const key = (fen) => fen.split(" ")[0];
const seen = new Set(),
  puzzles = [];
const freq = {};
let group = 0;
while (puzzles.length < 520) {
  group++;
  const game = new Chess(),
    history = [],
    choices = [];
  for (let ply = 0; ply < 166; ply++) {
    if (game.isGameOver()) break;
    const legal = game.moves({ verbose: true });
    const captures = legal.filter(
      (m) => m.captured && !m.promotion && !m.isEnPassant(),
    );
    if (ply >= 18 && captures.length) {
      const count = {};
      for (const p of game.board().flat().filter(Boolean)) {
        const k = p.color + p.type;
        count[k] = (count[k] || 0) + 1;
      }
      const fen = game.fen();
      for (const m of captures) {
        if (m.piece === "k" || m.captured === "k") continue;
        const enemy = m.color === "w" ? "b" : "w";
        if (count[m.color + m.piece] !== 1 || count[enemy + m.captured] !== 1)
          continue;
        const goal =
          color[m.color] +
          names[m.piece] +
          "吃" +
          color[enemy] +
          names[m.captured];
        const move = m.from + m.to;
        choices.push({
          group,
          fen,
          move,
          goal,
          history: [...history],
          nextFen: m.after,
        });
      }
    }
    const trades = captures.filter(
      (m) => m.captured === "p" || m.piece === "p",
    );
    const chosen =
      trades.length && rand() < 0.31
        ? pick(trades)
        : captures.length && rand() < 0.21
          ? pick(captures)
          : pick(legal);
    game.move(chosen);
    history.push(chosen.lan);
    if (choices.length >= 20) break;
  }
  for (const entry of choices)
    entry.priority = rand() + 0.04 * (freq[entry.goal] || 0);
  choices.sort((a, b) => a.priority - b.priority);
  let selected = 0;
  for (const { priority, ...q } of choices) {
    if (seen.has(key(q.fen))) continue;
    if (selected >= 5) break;
    freq[q.goal] = (freq[q.goal] || 0) + 1;
    selected++;
    const index = puzzles.length;
    seen.add(key(q.fen));
    puzzles.push({
      ...q,
      theme: index % 2,
      shiftX: Math.floor(rand() * 341) - 170,
      shiftY: Math.floor(rand() * 111) - 55,
      split: index < 380 ? "train" : index < 440 ? "validation" : "test",
    });
    if (
      puzzles.length === 380 ||
      puzzles.length === 440 ||
      puzzles.length === 520
    )
      break;
  }
  if (group % 10 === 0) console.log(group, puzzles.length);
  if (group > 1200) throw Error("Insufficient puzzles");
}
writeFileSync("puzzles.tmp", JSON.stringify(puzzles));
renameSync("puzzles.tmp", "puzzles.json");
console.log(group, puzzles.length, Object.keys(freq).length);
