import { Chessground } from "./node_modules/@lichess-org/chessground/dist/chessground.min.js";
import { Chess } from "../node_modules/chess.js/dist/esm/chess.js";

const el = (id) => document.getElementById(id);
const set = (id, value) => {
  el(id).textContent = String(value);
};
const puzzles = await (await fetch("../puzzles.json")).json();
let index = Number(new URLSearchParams(location.search).get("i") || 0);
let round;

function position() {
  const { shiftX, shiftY } = puzzles[index];
  el("board").style.left = Math.round((innerWidth - 544) / 2 + shiftX) + "px";
  el("board").style.top = Math.round((innerHeight - 544) / 2 + shiftY) + "px";
}

function load() {
  round?.api.destroy();
  const puzzle = puzzles[index];
  const game = new Chess(puzzle.fen);
  const color = game.turn() === "w" ? "white" : "black";
  const orientation = index % 2 ? "black" : "white";
  const dests = new Map();
  for (const { from, to } of game.moves({ verbose: true })) {
    if (!dests.has(from)) dests.set(from, []);
    if (!dests.get(from).includes(to)) dests.get(from).push(to);
  }
  const r = (round = { count: 0, down: null, done: false });
  // Only a move accepted by Chessground reaches this callback.
  function after(from, to) {
    if (r !== round || r.done) return;
    r.done = true;
    set("method", r.api.state.stats.dragged ? "drag" : "click");
    let move;
    try {
      move = game.move({ from, to, promotion: "q" });
    } catch {
      set("status", "invalid");
      return;
    }
    const fen = game.fen();
    set("fen", fen);
    // Chessground leaves en passant and promotion effects to the rules engine.
    if (move.isEnPassant() || move.isPromotion()) r.api.set({ fen });
    const consistent = r.api.getFen() === fen.split(" ")[0];
    set(
      "status",
      !consistent
        ? "invalid"
        : move.lan === puzzle.move && fen === puzzle.nextFen
          ? "success"
          : "wrong",
    );
  }
  position();
  r.api = Chessground(el("board"), {
    fen: puzzle.fen,
    turnColor: color,
    orientation,
    coordinates: false,
    highlight: { lastMove: false, check: false },
    animation: { enabled: false },
    movable: {
      free: false,
      color,
      dests,
      showDests: false,
      rookCastle: false,
      events: { after },
    },
    premovable: { enabled: false },
    predroppable: { enabled: false },
    drawable: { enabled: false, visible: false, defaultSnapToValidMove: false },
    draggable: {
      enabled: true,
      distance: 5,
      autoDistance: false,
      showGhost: false,
    },
    selectable: { enabled: true },
  });
  set("idx", index);
  set("orientation", orientation);
  set("fen", game.fen());
  set("method", "");
  set("settled", 0);
  set("status", "ready");
}

// Capture only the trusted gesture. The board independently resolves its squares.
addEventListener(
  "mousedown",
  (e) => {
    if (!e.isTrusted || e.button !== 0 || round.done) return;
    set("settled", 0);
    round.count++;
    round.down = [e.clientX, e.clientY];
  },
  true,
);
addEventListener(
  "mouseup",
  (e) => {
    const r = round;
    if (!e.isTrusted || e.button !== 0 || !r.down) return;
    const count = r.count;
    const drag = Math.hypot(e.clientX - r.down[0], e.clientY - r.down[1]) >= 5;
    r.down = null;
    // Chessground queues its after hook for a subsequent task.
    setTimeout(() => {
      if (r !== round || r.count !== count) return;
      if (!r.done) {
        if (count === 1 && !drag && r.api.state.selected)
          set("status", "selected");
        else {
          r.done = true;
          set("method", drag ? "drag" : "click");
          set("status", "invalid");
          r.api.stop();
        }
      }
      set("settled", 1);
    }, 30);
  },
  false,
);
addEventListener("resize", position);
addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() === "n" && !e.repeat) {
    index = (index + 1) % puzzles.length;
    load();
  }
});
load();
