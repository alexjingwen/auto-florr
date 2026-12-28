"""Offline cross-game training. Each update gives equal mass to every game."""
import random


def epochs(records, games, count, seed):
    games = tuple(games)
    if len(set(games)) != len(games) or len(games) < 2:
        raise ValueError('expected distinct games')
    groups = {game: [] for game in games}
    seen = set()
    for row in records:
        if row['split'] != 'train' or row['game'] not in groups:
            continue
        if row['id'] in seen:
            raise ValueError('duplicate example')
        groups[row['game']].append(row['id'])
        seen.add(row['id'])
    sizes = {len(group) for group in groups.values()}
    if len(sizes) != 1 or 0 in sizes:
        raise ValueError('supply the same positive quota for each game')
    rng = random.Random(seed)
    for _ in range(count):
        for group in groups.values():
            rng.shuffle(group)
        yield list(zip(*groups.values()))


def token_weights(lengths):
    """Scalar weight for each token, returned once per sequence."""
    if not lengths or min(lengths) <= 0:
        raise ValueError('empty training example')
    return [1 / (len(lengths) * length) for length in lengths]


def weighted_epochs(records, games, count, seed, max_steps=16):
    """Cover unequal pools once per epoch. Each item is (id, loss mass).

    Average each sequence over its tokens, then sum the weighted sequence
    losses. Each game contributes 1 / len(games) across step means.
    """
    games = tuple(games)
    if len(set(games)) != len(games) or len(games) < 2:
        raise ValueError('expected distinct games')
    if count < 1 or max_steps < 1:
        raise ValueError('expected positive epochs and steps')
    groups = {game: [] for game in games}
    records = list(records)
    held = {r[k] for r in records if r['split'] in ('valid','validation')
            for k in ('digest','end') if r.get(k)}
    seen, frames = set(), set()
    for r in records:
        if r['split'] != 'train' or r['game'] not in groups:
            continue
        if r['id'] in seen or r.get('digest') in frames:
            raise ValueError('duplicate example')
        if held.intersection((r.get('digest'),r.get('end'))):
            raise ValueError('validation frame in training data')
        seen.add(r['id'])
        if r.get('digest'):
            frames.add(r['digest'])
        groups[r['game']].append(r['id'])
    steps = min(max_steps, min(map(len,groups.values())))
    if not steps:
        raise ValueError('missing training game')
    rng = random.Random(seed)
    for _ in range(count):
        for group in groups.values():
            rng.shuffle(group)
        yield [[(idx, steps / (len(group)*len(groups)))
                for group in groups.values() for idx in group[j::steps]]
               for j in range(steps)]
