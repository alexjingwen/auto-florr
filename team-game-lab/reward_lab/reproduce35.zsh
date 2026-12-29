#!/bin/zsh
# 在已生成 34 期清单、特征和基线的干净实验目录复跑。
set -euo pipefail
cd "${0:A:h}"
umask 077
PY="$HOME/modelscope-env/bin/python"
for file in manifest.json balanced.safetensors; do
  [[ -f "$file" ]] || { print -u2 "缺少 $file"; exit 1; }
done
if [[ -e round35 || -e search35 || -e dev35.jsonl ]]; then
  print -u2 '请为一次全新搜索使用独立实验目录，避免混用现有回执。'
  exit 1
fi
"$PY" -Bu capture35.py
"$PY" -Bu cross35.py
cp cross35/manifest.json round35/cross.json
"$PY" -Bu sweep35.py
"$PY" -Bu predict34.py dev35 --dev --tags base balanced r35control r35_{00..26}
"$PY" -Bu infer35.py menuDev35 dev --tags base balanced r35control r35_{00..26}
"$PY" -B rank35.py
shortlist=($("$PY" -B -c 'import json;print(*json.load(open("round35/shortlist.json")))'))
"$PY" -Bu sweep35.py --repeats $shortlist r35control
"$PY" -Bu sweep35.py --refine
"$PY" -Bu predict34.py dev35x --dev --tags r35_x{00..11}
"$PY" -Bu infer35.py menuDev35x dev --tags r35_x{00..11}
"$PY" -B rank35.py --refine
finalists=($("$PY" -B -c 'import json;print(*json.load(open("round35/finalists.json")))'))
"$PY" -Bu sweep35.py --repeats $finalists
"$PY" -Bu infer35.py confirm35 extra --tags $("$PY" -B confirm35.py --tags)
"$PY" -B confirm35.py
"$PY" -Bu limit35.py
zsh complete35.zsh
"$PY" -Bu replay35.py
"$PY" -B audit35.py
locked=($("$PY" -B -c 'import json;print(*json.load(open("round35/selection.json"))["tags"])'))
for tag in $locked r35_18; do
  "$PY" -Bu track35.py "$tag" --steps 6 --pairs 18
done
"$PY" -B evidence35.py
