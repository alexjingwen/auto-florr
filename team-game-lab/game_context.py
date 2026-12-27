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
        fields = ('strategy','roles','inputs','score','scoreLabel','attacks','moves','reason','calls')
        summary = {key:result[key] for key in fields if key in result}
        if self.game == 'minecraft' and isinstance(result.get('lastTurn'),dict):
            # The round's aggregate input count does not describe its last route.
            turn = result['lastTurn']
            summary.update({k:turn[k] for k in ('start','end','heading','inputs','attempted') if k in turn})
        self.rounds.append(summary)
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
