"""Unit tests for optional Outlook calendar sync (ICS export and Microsoft Graph API)."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from build_learning_site import build
from outlook_sync import build_outlook_events, make_outlook_ics, sync_to_outlook_graph
from test_workflow import fixture


class OutlookIcsTests(unittest.TestCase):
    def test_outlook_ics_contains_publish_busy_and_alarm(self):
        plan = fixture()
        ics = make_outlook_ics(plan, base_url='https://example.com/course', reminder_minutes=15)
        unfolded = ics.replace('\r\n ', '')
        self.assertIn('METHOD:PUBLISH', unfolded)
        self.assertIn('X-MICROSOFT-CDO-BUSYSTATUS:BUSY', unfolded)
        self.assertIn('BEGIN:VALARM', unfolded)
        self.assertIn('TRIGGER:-PT15M', unfolded)
        self.assertIn('https://example.com/course#day-1', unfolded)
        self.assertIn('[KTP:units-test:day-1]', unfolded)
        self.assertEqual(ics.count('BEGIN:VEVENT'), 2)

    def test_outlook_ics_requires_study_time_unless_overridden(self):
        plan = fixture()
        del plan['course']['study_time']
        with self.assertRaises(ValueError):
            make_outlook_ics(plan)
        ics = make_outlook_ics(plan, study_time_override='19:30', reminder_minutes=0)
        self.assertNotIn('BEGIN:VALARM', ics)
        self.assertEqual(ics.count('BEGIN:VEVENT'), 2)

    def test_build_learning_site_optional_outlook_ics(self):
        plan = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'site'
            res = build(plan, out, outlook_ics=True, expected_days=2, expected_daily_minutes=12)
            self.assertTrue(Path(res['outlook_ics']).is_file())
            self.assertIn('METHOD:PUBLISH', Path(res['outlook_ics']).read_text(encoding='utf-8'))

    def test_cli_mode_ics_writes_file(self):
        plan = fixture()
        script = Path(__file__).with_name('outlook_sync.py').resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_file = root / 'plan.json'
            out_ics = root / 'out.ics'
            p_file.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
            run = subprocess.run([
                sys.executable, '-B', str(script),
                '--plan', str(p_file), '--mode', 'ics', '--output', str(out_ics),
            ], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(out_ics.is_file())


class OutlookGraphSyncTests(unittest.TestCase):
    def test_graph_dry_run_dedupe_and_conflict_handling(self):
        plan = fixture()
        events = build_outlook_events(plan)
        day1_tx = events[0]['transaction_id']
        day2_start = events[1]['start_utc'].strftime('%Y-%m-%dT%H:%M:%SZ')
        day2_end = events[1]['end_utc'].strftime('%Y-%m-%dT%H:%M:%SZ')

        # Case 1: Day 1 already exists (dedupe), Day 2 has a busy conflict
        def mock_conflict(method, url, token, payload=None):
            if method == 'GET':
                return {'value': [
                    {'id': 'ev-1', 'subject': events[0]['subject'], 'transactionId': day1_tx, 'showAs': 'busy',
                     'start': {'dateTime': events[0]['start_utc'].strftime('%Y-%m-%dT%H:%M:%SZ'), 'timeZone': 'UTC'},
                     'end': {'dateTime': events[0]['end_utc'].strftime('%Y-%m-%dT%H:%M:%SZ'), 'timeZone': 'UTC'}},
                    {'id': 'busy-2', 'subject': '组会', 'showAs': 'busy',
                     'start': {'dateTime': day2_start, 'timeZone': 'UTC'},
                     'end': {'dateTime': day2_end, 'timeZone': 'UTC'}},
                ]}
            raise AssertionError('Should not POST when conflict aborts')

        with self.assertRaisesRegex(ValueError, '冲突'):
            sync_to_outlook_graph(plan, token='fake-token', request_fn=mock_conflict)

        # Dry-run reports conflict without raising or posting
        dry = sync_to_outlook_graph(plan, token='fake-token', dry_run=True, request_fn=mock_conflict)
        self.assertEqual(dry['skipped_existing'], 1)
        self.assertEqual(len(dry['conflicts']), 1)
        self.assertEqual(dry['created'], 0)

        # Case 2: Clean calendar creates both events with no attendees and onlineMeeting=false
        posted = []

        def mock_clean(method, url, token, payload=None):
            if method == 'GET':
                return {'value': []}
            posted.append(payload)
            return {'id': f'created-{len(posted)}', 'webLink': 'https://outlook.live.com/event/1'}

        receipt = sync_to_outlook_graph(plan, token='secret-should-not-leak', request_fn=mock_clean)
        self.assertEqual(receipt['created'], 2)
        self.assertEqual(len(posted), 2)
        for p in posted:
            self.assertFalse(p['isOnlineMeeting'])
            self.assertEqual(p['attendees'], [])
            self.assertEqual(p['showAs'], 'busy')
        self.assertNotIn('secret-should-not-leak', json.dumps(receipt))

    def test_missing_token_rejected(self):
        with self.assertRaisesRegex(ValueError, 'OUTLOOK_ACCESS_TOKEN'):
            sync_to_outlook_graph(fixture(), token='')


if __name__ == '__main__':
    unittest.main()
