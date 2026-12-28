from unittest import TestCase
from mixed_batches import epochs, token_weights


class MixedTests(TestCase):
    def test_isolation_and_balance(self):
        rows = [dict(game=g, id=i, split='train') for i,g in enumerate('abab')]
        rows.append(dict(game='a', id=4, split='valid'))
        run = list(epochs(rows, 'ab', 6, 47))
        self.assertEqual(run, list(epochs(rows, 'ab', 6, 47)))
        self.assertEqual(len(run), 6)
        for batches in run:
            self.assertEqual(sorted(i for batch in batches for i in batch), list(range(4)))
            for batch in batches:
                self.assertEqual([rows[i]['game'] for i in batch], ['a','b'])
        for bad in [rows[:-2], rows+[rows[0]], []]:
            with self.assertRaises(ValueError):
                list(epochs(bad, 'ab', 1, 47))

    def test_equal_mass(self):
        lengths = [2, 35, 7]
        for n,w in zip(lengths, token_weights(lengths)):
            self.assertAlmostEqual(n*w, 1/3)
        with self.assertRaises(ValueError):
            token_weights([0])

    def test_unequal_pools_cover_once_and_balance(self):
        from mixed_batches import weighted_epochs
        rows=[dict(id=i,game=g,split='train',digest=str(i)) for i,g in enumerate('aabbbbbccc')]
        rows.append(dict(id=10,game='a',split='valid',digest='test',end='next'))
        for epoch in weighted_epochs(iter(rows),'abc',4,123):
            mass=dict.fromkeys('abc',0)
            ids=[]
            for batch in epoch:
                self.assertEqual({rows[i]['game'] for i,w in batch},set('abc'))
                for i,w in batch:
                    ids.append(i)
                    mass[rows[i]['game']]+=w/len(epoch)
            self.assertEqual(sorted(ids),list(range(10)))
            for value in mass.values():
                self.assertAlmostEqual(value,1/3)
        for extra in [dict(digest='test'),dict(end='next'),dict(digest='4'),dict(id=3)]:
            with self.assertRaises(ValueError):
                list(weighted_epochs([dict(rows[0],**extra)]+rows[1:],'abc',1,123))
