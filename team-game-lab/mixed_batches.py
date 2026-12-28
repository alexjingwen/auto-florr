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
