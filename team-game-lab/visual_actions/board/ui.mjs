import { Chess } from "./node_modules/chess.js/dist/esm/chess.js";
const glyphs = { k: "♚", q: "♛", b: "♝", n: "♞", r: "♜", p: "♟" };
const colors = [
  ["#ccdbde", "#77939d"],
  ["#e7cba4", "#ad8062"],
];
const side = 72;
export function algebraic(x, y) {
  if (!(x >= 0 && y >= 0 && x < 8 * side && y < 8 * side)) return null;
  return "abcdefgh"[Math.floor(x / side)] + (8 - Math.floor(y / side));
}

export class Round {
  constructor(puzzle) {
    this.puzzle = puzzle;
    this.game = new Chess(puzzle.fen);
    this.status = "ready";
    this.method = "";
    this.selected = null;
    this.held = null;
  }
  down(x, y) {
    if (this.status !== "ready" && this.status !== "selected") return;
    this.held = { square: algebraic(x, y), x, y };
  }
  up(x, y) {
    if (!this.held) return;
    const start = this.held;
    this.held = null;
    const end = algebraic(x, y);
    const drag = Math.hypot(x - start.x, y - start.y) >= 6;
    if (!drag && !this.selected) {
      this.selected = start.square;
      this.status = this.selected ? "selected" : "invalid";
      return;
    }
    const from = drag ? start.square : this.selected;
    this.method = drag ? "drag" : "click";
    if (!from || !end) {
      this.status = "invalid";
      return;
    }
    let action;
    try {
      action = this.game.move({ from, to: end, promotion: "q" });
    } catch {
      this.status = "invalid";
      return;
    }
    this.status =
      action.lan === this.puzzle.move && this.game.fen() === this.puzzle.nextFen
        ? "success"
        : "wrong";
  }
}

async function start() {
  const qs = new URLSearchParams(location.search);
  const el = (id) => document.getElementById(id);
  const board = el("board");
  const ctx = board.getContext("2d");
  const line = qs.has("line");
  const puzzles = await (
    await fetch(line ? "./line.json" : "./puzzles.json")
  ).json();
  let index = Number(qs.get("i") || 0);
  let round, theme, left, top;
  function paintFrame() {
    const w = board.width,
      h = board.height,
      margin = Math.round(0.05 * w);
    ctx.save();
    ctx.fillStyle = "#171c24";
    ctx.fillRect(0, 0, w, h);
    if (h > 700) {
      const titleY = Math.round(0.035 * h) + 20;
      const hintY = h - Math.round(0.035 * h) - 4;
      ctx.fillStyle = "#edf1f7";
      ctx.font = "bold 21px -apple-system, sans-serif";
      ctx.fillText(
        line
          ? round.game.isCheckmate()
            ? "弈场 · 将死"
            : "弈场 · 连续吃子练习"
          : "弈场 · 吃子练习",
        margin,
        titleY,
      );
      ctx.fillStyle = "#c2cbd8";
      ctx.font = "14px -apple-system, sans-serif";
      ctx.fillText("拖动棋子，或先后点击起点与终点", margin, hintY);
      ctx.textAlign = "right";
      ctx.fillText(line ? "下一手" : "下一题", w - margin, hintY);
      ctx.font = "14px ui-monospace, monospace";
      ctx.fillText("N", w - margin - 57, hintY);
      ctx.strokeStyle = "#667783";
      ctx.strokeRect(w - margin - 72.5, hintY - 15.5, 23, 21);
      ctx.font = "16px ui-monospace, monospace";
      ctx.fillStyle = "#93e5d3";
      ctx.fillText(round.status, w - margin, titleY);
    }
    ctx.restore();
  }
  function paint(pointer) {
    function draw(piece, x, y) {
      const glyph = glyphs[piece.type] + "\ufe0e";
      ctx.font = '64px "Apple Symbols", "DejaVu Sans", serif';
      ctx.fillStyle = piece.color === "w" ? "#ffffff" : "#10121a";
      const box = ctx.measureText(glyph);
      ctx.fillText(
        glyph,
        Math.round(
          x + (box.actualBoundingBoxLeft - box.actualBoundingBoxRight) / 2,
        ),
        Math.round(
          y + (box.actualBoundingBoxAscent - box.actualBoundingBoxDescent) / 2,
        ),
      );
    }
    paintFrame();
    ctx.save();
    ctx.translate(left, top);
    ctx.beginPath();
    ctx.rect(0, 0, 8 * side, 8 * side);
    ctx.clip();
    const rows = round.game.board();
    for (let i = 0; i < 8; i++)
      for (let j = 0; j < 8; j++) {
        ctx.fillStyle = colors[theme][(i + j) % 2];
        ctx.fillRect(side * j, side * i, side, side);
        const piece = rows[i][j];
        if (piece && (!pointer || piece.square !== round.held.square))
          draw(piece, side * (j + 0.5), side * (i + 0.5));
      }
    if (pointer && round.held.square) {
      const piece = round.game.get(round.held.square);
      if (piece) draw(piece, pointer.x, pointer.y);
    }
    ctx.restore();
    el("status").textContent = round.status;
    el("fen").textContent = round.game.fen();
    el("method").textContent = round.method;
  }
  function position() {
    const clamp = (a, b) => Math.max(0, Math.min(a, Math.round(a / 2 + b)));
    if (board.width !== innerWidth) board.width = innerWidth;
    if (board.height !== innerHeight) board.height = innerHeight;
    left = clamp(
      innerWidth - 8 * side,
      line ? (puzzles[0].shiftX ?? 0) : round.puzzle.shiftX,
    );
    top = clamp(
      innerHeight - 8 * side,
      line ? (puzzles[0].shiftY ?? 0) : round.puzzle.shiftY,
    );
  }
  function load() {
    round = new Round(puzzles[index]);
    theme = qs.has("theme")
      ? Number(qs.get("theme"))
      : (round.puzzle.theme ?? 0);
    position();
    paint();
    el("idx").textContent = String(index);
  }
  function relative(e) {
    const bounds = board.getBoundingClientRect();
    return {
      x: e.clientX - bounds.left - left,
      y: e.clientY - bounds.top - top,
    };
  }
  board.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    const point = relative(e);
    if (!algebraic(point.x, point.y)) return;
    round.down(point.x, point.y);
    if (round.held) board.setPointerCapture(e.pointerId);
  });
  board.addEventListener("pointermove", (e) => {
    if (round.held && e.isPrimary) paint(relative(e));
  });
  board.addEventListener("pointerup", (e) => {
    if (!round.held || !e.isPrimary) return;
    const point = relative(e);
    round.up(point.x, point.y);
    paint();
  });
  board.addEventListener("pointercancel", () => {
    round.held = null;
    round.status = "invalid";
    paint();
  });
  addEventListener("resize", () => {
    position();
    paint();
  });
  addEventListener("keydown", (e) => {
    if (e.key.toLowerCase() === "n" && !e.repeat) {
      if (line) {
        if (round.status !== "success" || index + 1 === puzzles.length) return;
        if (round.game.fen() !== puzzles[index + 1].fen)
          throw Error("Broken line");
        // Keep the live Chess instance and move history for both sides.
        round.puzzle = puzzles[++index];
        round.held = round.selected = null;
        round.status = "ready";
        round.method = "";
        paint();
        el("idx").textContent = String(index);
        return;
      }
      index = (index + 1) % puzzles.length;
      load();
    }
  });
  load();
  requestAnimationFrame(function tick() {
    requestAnimationFrame(tick);
  });
}
if (typeof document !== "undefined")
  start().catch((e) => {
    document.getElementById("status").textContent = "error";
    console.error(e);
  });
