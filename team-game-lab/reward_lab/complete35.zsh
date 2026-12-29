#!/bin/zsh
set -eu
cd "${0:A:h}"
PY="$HOME/modelscope-env/bin/python"
"$PY" -Bu predict34.py dev35y --dev --tags r35_y{00..12} >dev35y.log 2>&1
"$PY" -Bu infer35.py menuDev35y dev --tags r35_y{00..12} >menuDev35y.log 2>&1
tag=$(python3 -B finish35.py rank)
echo "edge candidate $tag"
"$PY" -Bu finish35.py train "$tag" >retrain35.log 2>&1
"$PY" -Bu infer35.py edgeValidate35 extra --tags "$tag" "${tag}s3561" "${tag}s3593" >edgeValidate35.log 2>&1
tags=($(python3 -B finish35.py lock))
echo "locked $tags"
"$PY" -Bu infer35.py blind35 test --tags $tags >blind35.log 2>&1
"$PY" -Bu infer35.py transfer35 cross --tags $tags >transfer35.log 2>&1
