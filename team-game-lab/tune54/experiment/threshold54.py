"""Mechanism comprehension probe, independent of movement, no input dispatch."""
import json
from pathlib import Path
from qwen53 import request, generate
import strategy54

def probe(node, points):
    payload = strategy54.compact(dict(food=points, health=16.8, 知识库参考={"nodes":[node]}))
    payload["核对任务"]="只回答该知识结论的数值前提是否成立，写比较依据。"
    props = dict(evidence=dict(type="string"), applies=dict(type="boolean"))
    result = generate(request(strategy54.PLAN+'\n'+strategy54.CITE, payload, props, limit=180))
    return dict(points=points, **result)

if __name__=="__main__":
    node=dict(id="n12.0",condition="饱食度栏中鸡腿图标达到九个或以上时",claim="生命值会开始自动恢复")
    data=[]
    for points in (17,18,16,19):
        data.append(probe(node,points))
        print(data[-1],flush=True)
    Path("threshold.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
