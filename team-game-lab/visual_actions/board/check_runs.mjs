// Post-run only. This module is never imported by the game or policy.
import { readFileSync } from "node:fs";
import { Chess } from "chess.js";

const puzzles = JSON.parse(
  readFileSync(new URL("./puzzles.json", import.meta.url)),
);
const methods = ["drag", "click"];
const tally = () => ({
  total: 0,
  sent: 0,
  success: 0,
  sourceCorrect: 0,
  targetCorrect: 0,
  sourceOnly: 0,
  targetOnly: 0,
  bothWrong: 0,
  bothCorrect: 0,
  targetWrong: 0,
  invalid: 0,
  wrongLegal: 0,
  notSent: 0,
  incomplete: 0,
  methodMismatch: 0,
  fenMismatch: 0,
  hitMismatch: 0,
  unverified: 0,
});
const result = {
  total: tally(),
  byMethod: { drag: tally(), click: tally() },
  bySplit: {},
  uniquePuzzles: 0,
  pairedPuzzles: 0,
  bothMethodsSuccess: 0,
  unmatched: 0,
  issues: [],
};
const pairs = new Map();
function inspect(row, line) {
  const q = puzzles[row.i];
  const issue = (reason) =>
    result.issues.push({ line, i: row.i, how: row.how, reason });
  if (!Number.isInteger(row.i) || !q || !methods.includes(row.how)) {
    issue("unknown puzzle or gesture");
    result.unmatched++;
    return;
  }
  const split = (result.bySplit[q.split] ??= tally());
  const inc = (field) => {
    for (const t of [result.total, result.byMethod[row.how], split]) t[field]++;
  };
  inc("total");
  let verified = true;
  const check = (test, why) => {
    if (!test) {
      issue(why);
      verified = false;
    }
  };
  check(row.game === "chess" && row.op === "result", "unexpected row type");
  check(
    row.key === "chess-" + row.i + "-0" ||
      (row.how === "click" && row.key === "chess-" + row.i + "-1"),
    "puzzle id/key mismatch",
  );
  const ground = row.renderer === "ground";
  check(
    ground || row.renderer === undefined || row.renderer === "canvas",
    "unknown renderer",
  );
  const pairKey = (ground ? "ground:" : "canvas:") + row.i;
  const pair = pairs.get(pairKey) ?? {};
  check(!Object.hasOwn(pair, row.how), "duplicate puzzle gesture");
  pairs.set(pairKey, pair);
  const a = row.before ?? {},
    b = row.after ?? {};
  check(q.goal === row.goal, "goal mismatch");
  check(a.status === "ready" && a.method === "", "unexpected starting status");
  const cell = ground ? 68 : 72,
    edge = 8 * cell;
  check(
    Number.isInteger(row.w) &&
      Number.isInteger(row.h) &&
      row.w >= edge &&
      row.h >= edge &&
      Number.isInteger(row.x) &&
      Number.isInteger(row.y),
    "bad input geometry",
  );
  const cmd = row.cmd ?? {};
  const u = row.x + cmd.dx,
    v = row.y + cmd.dy,
    x = u + cmd.drag?.[0],
    y = v + cmd.drag?.[1];
  const possible =
    cmd.act === true &&
    Array.isArray(cmd.drag) &&
    cmd.drag.length === 2 &&
    [u, v, x, y].every(Number.isInteger) &&
    Math.min(u, v, x, y) >= 0 &&
    u < row.w &&
    x < row.w &&
    v < row.h &&
    y < row.h;
  check(possible === row.sent, "dispatch mismatch");
  const margin = (space, shift) => {
    const offset = Math.round(space / 2 + shift);
    return ground ? offset : Math.max(0, Math.min(space, offset));
  };
  const left = margin(row.w - edge, q.shiftX),
    top = margin(row.h - edge, q.shiftY);
  const flipped = ground && row.i % 2 === 1;
  function square(px, py) {
    const c = Math.floor((px - left) / cell),
      r = Math.floor((py - top) / cell);
    if (!(c >= 0 && c < 8 && r >= 0 && r < 8)) return null;
    return "abcdefgh"[flipped ? 7 - c : c] + (flipped ? r + 1 : 8 - r);
  }
  const from = square(u, v),
    to = square(x, y);
  let method = "",
    status = "ready",
    correct = false;
  const game = new Chess(q.fen);
  if (!row.sent) inc("notSent");
  else {
    inc("sent");
    const sourceOK = from === q.move.slice(0, 2),
      targetOK = to === q.move.slice(2, 4);
    if (sourceOK) inc("sourceCorrect");
    if (targetOK) inc("targetCorrect");
    else inc("targetWrong");
    inc(
      sourceOK
        ? targetOK
          ? "bothCorrect"
          : "sourceOnly"
        : targetOK
          ? "targetOnly"
          : "bothWrong",
    );
    const drag = row.how === "drag",
      dist = Math.hypot(x - u, y - v);
    // Chessground receives mouse events even outside the board. A press on an
    // empty square or opposing piece cannot start a selection.
    if (ground && drag && dist < 5) {
      if (from && game.get(from)?.color === game.turn()) status = "selected";
      else {
        status = "invalid";
        method = "click";
      }
    } else if (ground || (drag ? from && dist >= 6 : from && to)) {
      method = row.how;
      let actual;
      if (from && to) {
        try {
          actual = game.move({ from, to, promotion: "q" });
        } catch {}
      }
      if (!actual) status = "invalid";
      else if (actual.lan === q.move && game.fen() === q.nextFen) {
        status = "success";
        correct = true;
      } else status = "wrong";
    } else if (from || (!drag && to)) status = "selected";
  }
  if (b.status === "invalid") inc("invalid");
  if (b.status === "wrong") inc("wrongLegal");
  if (row.sent && ["ready", "selected"].includes(b.status)) inc("incomplete");
  if (b.method !== method) {
    inc("methodMismatch");
    check(false, "gesture mismatch");
  }
  if (q.fen !== a.fen || b.fen !== game.fen()) {
    inc("fenMismatch");
    check(false, "FEN mismatch");
  }
  check(status === b.status, "status mismatch");
  if (row.hit !== correct) {
    inc("hitMismatch");
    check(false, "reported score mismatch");
  }
  if (!verified) inc("unverified");
  if (correct && verified) inc("success");
  pair[row.how] = correct && verified;
}
try {
  const path = process.argv[2];
  if (!path) throw Error("Pass the scores.jsonl path");
  const lines = readFileSync(path, "utf8").trimEnd().split("\n");
  for (const [index, line] of lines.entries())
    if (line.trim()) inspect(JSON.parse(line), index + 1);
  result.uniquePuzzles = pairs.size;
  if (!pairs.size) result.issues.push({ reason: "empty or invalid run" });
  for (const p of pairs.values()) {
    if (Object.hasOwn(p, "drag") && Object.hasOwn(p, "click"))
      result.pairedPuzzles++;
    if (p.drag && p.click) result.bothMethodsSuccess++;
  }
} catch (e) {
  result.issues.push({ reason: e.message });
}
console.log(JSON.stringify(result));
if (result.issues.length) process.exitCode = 1;
