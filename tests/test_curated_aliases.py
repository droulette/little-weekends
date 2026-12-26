"""Synthetic merge fixtures reproducing the verified San Leandro alias case."""
import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from collect_events import merge_events

NOW = datetime(2026, 12, 26, 17, tzinfo=timezone.utc)
PRIMARY = 'san-leandro-mlk-celebration-2027-01-16'
SECONDARY = 'event-86010a58c47e50a520'
LOCAL_URL = 'https://www.alamedakids.org/san-leandro-dr-martin-luther-king-jr-celebration'
GUIDE_URL = 'https://www.510families.com/calendar/dr-martin-luther-king-jr-celebration-2/'


class CuratedAliasTests(unittest.TestCase):
    def setUp(self):
        self.imported = dict(
            id=SECONDARY, title='San Leandro - Dr. Martin Luther King Jr. Celebration',
            date='2027-01-16', start='10:30', end='12:00', city='San Leandro',
            venue='Marina Community Center, 15301 Wicks Blvd., San Leandro',
            price='Free', min=None, max=None, cat='Celebrations',
            source_id='alamedakids', source='Alameda Kids · free family events',
            status='Local calendar', url=LOCAL_URL, desc='Synthetic importer fixture.',
            checked_at=NOW.isoformat())
        # Keep fixtures independent of expiring production curation data.
        self.curated = dict(
            self.imported, id=PRIMARY, title='Dr. Martin Luther King, Jr. Celebration',
            source_id='curated', source='City of San Leandro · organizer and local calendars',
            url='https://www.sanleandro.org/Calendar.aspx?EID=8215',
            also_listed_at=[GUIDE_URL, LOCAL_URL], alternate_ids=[SECONDARY])
        # Reproduce the two separate cards from before the verified alias.
        old = copy.deepcopy(self.curated)
        old['also_listed_at'] = [GUIDE_URL]
        old.pop('alternate_ids', None)
        self.previous = [old, copy.deepcopy(self.imported)]

    def test_existing_duplicate_keeps_primary_id_provenance_and_saved_alias(self):
        self.assertIn(GUIDE_URL, self.curated['also_listed_at'])
        self.assertIn(LOCAL_URL, self.curated['also_listed_at'])
        self.assertIn(SECONDARY, self.curated['alternate_ids'])
        previous = self.previous
        for _ in range(2):
            merged = merge_events(previous, [self.curated], [self.imported], NOW)
            self.assertEqual(len(merged), 1)
            event = merged[0]
            self.assertEqual(event['id'], PRIMARY)
            self.assertIn(SECONDARY, event['alternate_ids'])
            self.assertTrue({GUIDE_URL, LOCAL_URL} <= set(event['also_listed_at']))
            self.assertTrue({'curated', 'alamedakids'} <=
                            {item['source_id'] for item in event['listings']})
            self.assertTrue({self.curated['url'], LOCAL_URL} <=
                            {item['url'] for item in event['listings']})
            previous = merged

    def test_different_time_is_not_merged(self):
        later = dict(self.imported, id='synthetic-later', start='13:00', end='14:30')
        merged = merge_events(self.previous, [self.curated], [self.imported, later], NOW)
        self.assertEqual({e['id'] for e in merged}, {PRIMARY, 'synthetic-later'})
        self.assertEqual(next(e for e in merged if e['id'] == 'synthetic-later')['alternate_ids'], [])

    def test_different_date_is_not_merged(self):
        other = dict(self.imported, id='synthetic-other-day', date='2027-01-17')
        merged = merge_events(self.previous, [self.curated], [self.imported, other], NOW)
        self.assertEqual({e['id'] for e in merged}, {PRIMARY, 'synthetic-other-day'})
        self.assertEqual(next(e for e in merged if e['id'] == 'synthetic-other-day')['alternate_ids'], [])


if __name__ == '__main__':
    unittest.main()
