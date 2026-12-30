"""Two pre-existing transitions. The experiment issues no live account input."""

from records49 import read, T, root
from cooperate49 import verify, growth
from score49 import save


def main():
    directory = root / "florr-tier/fixtures"
    out = []
    for role, first, last in [("A", "070453", "070519"), ("B", "070907", "070933")]:
        src, dst = [directory / f"{role}-inventory-{i}.png" for i in [first, last]]
        a, b = growth.read(src), growth.read(dst)
        ref = dict(intent="拖动", source="Rare-刺", target="主栏第3格")
        saved = next(
            (r["plan"] for r in read(T / "plans.jsonl") if r["file"] == src.name), None
        )
        assert not saved or all(saved[k] == v for k, v in ref.items())
        out.append(
            dict(
                origin="saved_plan" if saved else "historical_reference",
                actual=verify(saved or ref, a, b),
                stale=verify(ref, a, a),
                other_target=verify(dict(ref, target="主栏第5格"), a, b),
                missing=verify(ref, a, {}),
            )
        )
    save(T / "results/outcomes.csv", out)


if __name__ == "__main__":
    main()
