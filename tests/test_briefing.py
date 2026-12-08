import json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import briefing  # noqa: E402


class BriefingTests(unittest.TestCase):
    def setUp(self):
        self.items = briefing.priorities(os.path.join(ROOT, 'outputs'))

    def test_every_open_human_flag_appears_once(self):
        flags = json.load(open(os.path.join(ROOT, 'outputs', 'flags.json'), encoding='utf-8'))
        expected = {f['id'] for f in flags if f.get('needs_human') and not f.get('resolved')}
        listed = [fid for x in self.items for fid in x['flag_ids']]
        self.assertEqual(sorted(listed), sorted(expected))

    def test_ranked_by_tier(self):
        ranks = [briefing.TIER_RANK[x['tier']] for x in self.items]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual([x['rank'] for x in self.items], list(range(1, len(self.items) + 1)))

    def test_every_item_says_what_to_do(self):
        for x in self.items:
            self.assertTrue(x['what_to_do'].strip())

    def test_run_of_show_has_every_block(self):
        text = briefing.run_of_show_txt(os.path.join(ROOT, 'outputs'))
        conf = json.load(open(os.path.join(ROOT, 'data', 'conference.json'), encoding='utf-8'))
        for b in conf['blocks']:
            self.assertIn(b['title'].split(' / ')[0], text)


if __name__ == '__main__':
    unittest.main()
