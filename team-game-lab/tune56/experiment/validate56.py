from policy56 import *


def verify():
    base, _ = load(".", None)
    rows = []
    for q in ["A B C D", "采集 放置 等待 手持", "石镐 炉子 原木"]:
        ids = context("game", "选出首个选项", q.split())
        h = hidden(ids)
        r = post(
            "completion",
            dict(
                prompt=ids,
                n_predict=1,
                n_probs=6,
                temperature=1,
                top_p=1,
                top_k=0,
                min_p=0,
            ),
            11439,
            25,
        )
        top = r["completion_probabilities"][0]["top_logprobs"]
        z = np.array([i["logprob"] for i in top], float)
        actual = base[[i["id"] for i in top]] @ h
        diff = np.max(abs((actual - actual[0]) - (z - z[0])))
        rows.append(
            dict(
                n=len(top), agreed=bool(actual.argmax() == 0), max_gap_error=float(diff)
            )
        )
    print(rows, flush=True)
    Path("reprojection.json").write_text(fmt(rows))


if __name__ == "__main__":
    verify()
