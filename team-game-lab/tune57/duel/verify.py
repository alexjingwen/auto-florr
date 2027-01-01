from pair import score
import json
from pathlib import Path
assert score()==json.load(open("score.json"))
deck=json.load(open("deck.json"))
for label,q in json.load(open("heads.json")).items():
 for group,tot in q["report"].items():
  selected=[x for x in deck if x["order"]==0 and (group=="all" or group==("other" if x['game']!="minecraft" else ("real_mc" if x["split"]=="test"else "mc_challenge")))]
  grades=[c["grades"][q["positions"][c["id"]]]for c in selected]
  assert tot==dict(n=len(grades),correct=sum(g[0]==1 for g in grades),points=sum(g[0]for g in grades),risk=sum(g[1] for g in grades))
print("Verified 248 decisions, 150 cached Qwen head scores")
