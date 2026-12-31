"""Append reviewed Minecraft revisions, retaining the existing history and other games."""

import sqlite3, json
from contextlib import closing
from pathlib import Path
import game_knowledge as kb


def publish(stage, live=None):
    game = "minecraft"
    src = Path(stage).resolve(strict=True)
    dst = Path(live or kb.DB).resolve(strict=True)
    if src.samefile(dst):
        raise ValueError("use separate databases")
    with (
        closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as candidate,
        closing(sqlite3.connect(dst, timeout=4)) as db,
    ):
        candidate.execute("BEGIN")
        new = kb.history(candidate, game)
        with db:
            db.execute("BEGIN IMMEDIATE")
            before = kb.history(db, game)
            if kb.history(candidate, game, before[0]) != before:
                raise ValueError("stage and running database diverged")
            for row in candidate.execute(
                "SELECT game,seq,batch,request,answer,digest FROM revisions WHERE game=? AND seq>? ORDER BY seq",
                (game, before[0]),
            ):
                answer = json.loads(row[4])
                changes = answer.get("changes", [])
                if (
                    not answer.get("assessment")
                    or len(changes) != 1
                    or changes[0]["op"] != "add"
                ):
                    raise ValueError("only single reviewed additions allowed")
                db.execute(
                    "INSERT INTO revisions(game,seq,batch,request,answer,digest) VALUES(?,?,?,?,?,?)",
                    row,
                )
            if kb.history(db, game) != new:
                raise ValueError("publish verification failed")
            return {"previous": before[0], "version": new[0], "entries": len(new[2])}
