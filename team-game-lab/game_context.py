"""A job owns its game history. No global chat state or saved screenshots."""
import json
import os

ENV = 'AUTOPLAY_GAME_HISTORY'


class GameContext:
    def __init__(self, game):
        self.game = game
        self.rounds = []

    def remember(self, result):
        if result.get('game') != self.game:
            raise ValueError('不能混入其他游戏的上下文')
        fields = ('strategy','roles','inputs','score','scoreLabel','attacks','moves','reason','calls','terrainChange','guideChoice','combat','objectives','intents','menuFeedback',
                'health','food','safety','results','inventory','perRole','checks')
        self.rounds.append({key:result[key] for key in fields if key in result})
        self.rounds = self.rounds[-3:]

    def payload(self):
        return dict(game=self.game, recent=list(self.rounds))

    def environment(self, base):
        return dict(base, **{ENV:json.dumps(self.payload(), ensure_ascii=False)})


def previous(game):
    payload = json.loads(os.environ.get(ENV,'{}'))
    if payload.get('game') != game:
        return []
    return payload.get('recent',[])[-3:]
