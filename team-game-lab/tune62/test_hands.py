import json
import unittest
from hands import summarize

def request(n=1,held='dirt',has=1,offer=True):
    data={'现场':{'持有':{'stone_pickaxe':has},'手持':held},
          '选项':{'0':'清障','1':'手持 stone_pickaxe' if offer else '其他'}}
    return {'event':'qwen.request','seq':n},{'messages':[{'content':json.dumps(data)}]}

def reply(text='石镐已在手',pick=0):
    return {'event':'qwen.public'},{'content':json.dumps({'plan':text,'choice':pick})}

class Replay(unittest.TestCase):
    def test_actions_and_other_calls(self):
        rows=[request(),({'event':'qwen.request'},{'payload':{}}),({'event':'qwen.public'},{'output':{}}),reply(),
              request(3),reply('石镐已到手',1),request(4),reply('从背包换手',1)]
        data=summarize(rows)
        self.assertEqual(data['counts']['explicit_claim'],1)
        self.assertEqual(data['counts']['claim_and_clear'],1)
        self.assertEqual(data['counts']['equip_selected'],2)
        self.assertEqual(data['counts']['eligible'],3)
    def test_context(self):
        for params in ({'held':'stone_pickaxe'},{'offer':False},{'held':None},{'has':0}):
            self.assertNotIn('eligible',summarize([request(**params),reply()])['counts'])
    def test_missing_and_overlapping(self):
        self.assertEqual(summarize([request()])['pending'],1)
        self.assertRaises(ValueError,summarize,[request(),request(2)])
        self.assertRaises(ValueError,summarize,[reply()])
        self.assertEqual(summarize([request(),({'event':'qwen.public'},{'content':'bad'})])['counts']['invalid'],1)
