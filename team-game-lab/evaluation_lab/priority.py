"""边界条件回归。只校验危险信号，不给模型指定方向，也不把信号当成脱险。"""


def collect():
    import actor_priority

    mc = {"gameMode": "survival", "health": 20}
    cases = {
        "minecraft": [
            ("healthy", mc, {}, False),
            ("enemy", dict(mc, safety={"enemy": "zombie"}), {}, True),
            ("wet", dict(mc, health=10, safety={"wet": True}), {}, True),
            ("wet_healthy", dict(mc, safety={"wet": True}), {}, False),
            ("critical", dict(mc, health=6), {}, True),
            ("damage", dict(mc, health=18), mc, True),
            ("healed", mc, dict(mc, health=12), False),
            ("dead", dict(mc, health=0), mc, False),
            ("unknown_hp", dict(mc, health=None), mc, False),
            ("creative", dict(mc, health=3, gameMode="creative"), {}, False),
        ],
        "florr": [
            ("healthy", dict(hp=1), {}, False),
            ("low", dict(hp=0.25), {}, True),
            ("damage", dict(hp=0.82), dict(hp=1), True),
            ("near", dict(hp=0.8, bars=[[0, 0, 0.12]]), {}, True),
            ("far", dict(hp=0.9, bars=[[0, 0, 0.6]]), {}, False),
            ("surrounded", dict(hp=0.9, bars=[[0, 0, 0.20], [0, 0, 0.22]]), {}, True),
            ("unknown_hp", dict(hp=None), {}, False),
            ("dead", dict(hp=0), dict(hp=0.7), False),
        ],
    }
    for game, rows in cases.items():
        for name, state, prev, expected in rows:
            reasons = actor_priority.danger(game, state, prev)
            urgent = bool(reasons and actor_priority.local_goal(reasons).get("urgent"))
            yield dict(
                id="priority-" + game + "-" + name,
                domain="priority",
                scenario=game + "_" + name,
                kind="policy_fixture",
                source="priority.py",
                outcome="pass" if expected == urgent else "fail",
                detail=dict(
                    game=game,
                    state=state,
                    previous=prev,
                    expected_urgent=expected,
                    urgent=urgent,
                ),
            )
