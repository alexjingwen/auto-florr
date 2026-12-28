from unittest import TestCase
from team_mc import passages


class ClearanceTests(TestCase):
    def front(self, foot, head, floor='dirt', top='air'):
        blocks=[dict(x=0,z=-1,y=y,name=name) for y,name in
                enumerate([floor,foot,head,top],-1)]
        blocks.append(dict(x=0,z=0,y=2,name='air'))
        return passages(dict(blocks=blocks))['前'][0]

    def test_plants_and_hazards(self):
        self.assertEqual(self.front('tall_grass','tall_grass'),'净空')
        self.assertEqual(self.front('short_grass','air','lava'),'无安全地面')
        self.assertEqual(self.front('air','air','fern'),'无安全地面')
        self.assertEqual(self.front('bamboo','bamboo'),'头部受阻')
        self.assertEqual(self.front('sweet_berry_bush','air'),'台阶或障碍')
        self.assertEqual(self.front('podzol','fern'),'可登台阶')
        self.assertEqual(self.front('podzol','fern',top='stone'),'台阶或障碍')
