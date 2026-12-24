from pathlib import Path
import unittest
from colonies import snapshot

SAVE = Path(__file__).parent / 'fixtures' / 'colony-2255-05-30.sav'


class SaveTest(unittest.TestCase):
    def test_queue_snapshot(self):
        state = snapshot(SAVE)
        self.assertEqual(state['save_sha256'], '639d329940e0aba171fb477bcb5bd95c7e2e53d18733432762fcbf5cd0cd631a')
        self.assertEqual(state['date'], '2255.05.30')
        self.assertEqual(state['stockpile']['minerals'], '11800')
        colonies = state['colonies']
        self.assertEqual(len(colonies), 6)
        self.assertEqual(len({c['planet_id'] for c in colonies}), 6)
        for c in colonies:
            self.assertTrue(c['controlled'])
            self.assertEqual(c['automation'], 'no')
            self.assertEqual(len(c['queue']), 1)
            self.assertEqual(c['queue'][0]['order'], ['buildable_planet_upgrade_building'])
        self.assertEqual(len({c['queue'][0]['id'] for c in colonies}), 6)
