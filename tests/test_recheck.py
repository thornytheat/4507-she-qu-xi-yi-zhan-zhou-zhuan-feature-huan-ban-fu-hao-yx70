from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rinsequeue.desk import SearchDesk
from rinsequeue.server import HttpService
from rinsequeue.settings import QUERY_ROUTE, default_sample, disturbance_sample, read
from rinsequeue.storage import Fault
from rinsequeue.cycle_constraints.contracts import Reader
from rinsequeue.station_advice import recheck as continuation


class TestContinuationRecheck(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.sqlite3'
        self.source, self.wave = read(default_sample()), read(disturbance_sample())
        self.actor = Reader.decode(self.source['reader'])
        self.desk = SearchDesk(self.path, clock=lambda: self.wave['clock'])
        self.desk.seed()
        self.first = self.desk.query(self.source['query'], self.actor)
        for step in self.wave['steps']:
            self.desk.apply(step['action'], step['payload'])
        # 换版后用新进程重新打开库，模拟居民带着旧回执半路复算。
        self.reopened = SearchDesk(self.path, clock=lambda: self.wave['clock'])
        self.follow = {'at': self.wave['query']['at']}

    def keys(self, receipt):
        return {item.get('key') for item in receipt['station_queue']}

    def test_original_receipt_stays_frozen_even_when_expired(self):
        # 签发时的预测原样保留：换版后旧回执作为当前证据已失效，
        # 但其固化的裁决内容仍可凭归属直接读出，且不被续用复算覆盖。
        with self.assertRaises(Fault) as expired:
            self.reopened.receipt(self.first['id'], self.actor)
        self.assertEqual(expired.exception.reason, 'RECEIPT_EXPIRED')
        with self.reopened.store.transaction(read=True) as ledger:
            frozen = continuation.stored_receipt(ledger, self.first['id'], self.actor)
        import json
        document = json.loads(frozen['body'])
        self.assertEqual(document['trace']['result_digest'], self.first['trace']['result_digest'])
        self.assertEqual(document['station_queue'], self.first['station_queue'])

    def test_recheck_uses_post_swap_features_and_reports_binding_move(self):
        verdict = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        self.assertTrue(verdict['binding']['edition_changed'])
        self.assertEqual(verdict['binding']['issued_binding'], self.first['live_binding'])
        self.assertNotEqual(verdict['binding']['live_binding'], self.first['live_binding'])
        # 复算队列来自换版后的 cycle.v2 特征。
        self.assertTrue(verdict['station_queue'])
        sources = {item['detail']['feature']['source'] for item in verdict['station_queue']}
        self.assertIn('cycle.v2', sources)

    def test_recheck_disables_original_when_station_can_no_longer_meet_deadline(self):
        verdict = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        original = self.first['station_queue'][0]['key']
        self.assertEqual(verdict['continuation']['original_station'], original)
        # 原站在换版后被管制（W-A15 维护），队列里已无原站，应停用原建议。
        self.assertNotIn(original, self.keys(verdict))
        self.assertFalse(verdict['continuation']['continue_original'])
        self.assertEqual(verdict['continuation']['reason'], 'ORIGINAL_STATION_UNAVAILABLE')
        self.assertTrue(verdict['continuation']['station_switch_recommended'])

    def test_forecast_carries_absolute_start_and_deadline(self):
        verdict = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        deadline = self.source['query']['start'] + 40 * 60
        for forecast in verdict['continuation']['forecasts']:
            self.assertEqual(forecast['deadline_at'], deadline)
            self.assertIsNotNone(forecast['estimated_start_at'])
            self.assertEqual(forecast['meets_deadline'], forecast['estimated_start_at'] <= deadline)

    def test_late_arriving_observation_is_excluded_from_recheck_prediction(self):
        # arrives-after-cutoff：采样早于复算时刻但到达更晚，不得计入当次预测。
        # 复算时刻 1790005800 之前不可见的样本不进入特征（TRAP-42 在续用链路同样生效）。
        verdict = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        used = {f['feature']['sampled'] for f in verdict['continuation']['forecasts'] if f['feature']['sampled']}
        self.assertNotIn(1790005400, used)

    def test_recheck_result_is_itself_persisted_and_reproducible(self):
        verdict = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        replay = self.reopened.receipt(verdict['id'], self.actor)
        self.assertEqual(replay['continuation'], verdict['continuation'])
        self.assertEqual(replay['station_queue'], verdict['station_queue'])

    def test_same_recheck_is_idempotent(self):
        first = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        second = self.reopened.recheck(self.first['id'], self.follow, self.actor)
        self.assertEqual(first, second)

    def test_unknown_or_foreign_receipt_is_rejected(self):
        with self.assertRaises(Fault) as missing:
            self.reopened.recheck('no-such-receipt', self.follow, self.actor)
        self.assertEqual(missing.exception.reason, 'RECEIPT_MISSING')
        other = Reader('intruder', ('public',))
        with self.assertRaises(Fault) as denied:
            self.reopened.recheck(self.first['id'], self.follow, other)
        self.assertEqual(denied.exception.reason, 'RECEIPT_MISSING')

    def test_future_recheck_time_is_rejected(self):
        with self.assertRaises(Fault) as rejected:
            self.reopened.recheck(self.first['id'], {'at': self.wave['clock'] + 1}, self.actor)
        self.assertEqual(rejected.exception.reason, 'FUTURE_QUERY')

    def test_http_route_exposes_recheck(self):
        http = HttpService(self.reopened, 'operation-write',
                           {'reader-session': self.source['reader']})
        routes = http.dispatch('GET', '/routes')['routes']
        self.assertIn('POST /api/recheck/{id}', routes)
        verdict = http.dispatch('POST', f'/api/recheck/{self.first["id"]}', self.follow,
                                'Bearer reader-session')
        self.assertIn('continuation', verdict)


class TestRecheckJudgement(unittest.TestCase):
    def test_missed_deadline_marks_original_stopped(self):
        # 直接构造裁决：原站仍在队列但开洗时刻晚于约定时限。
        from rinsequeue.turnaround.contracts import Offer

        class FakeCandidate:
            def __init__(self, key):
                self.key = key

        late = Offer(FakeCandidate('OLD'), 1.0, 'X',
                     {'cycle_schedule': [{'estimated_start_min': 55}],
                      'feature': {'source': 'cycle.v2', 'reason': 'V2_MACHINE_MINUTES', 'sampled': 10}})

        class FakeDemand:
            start = 1000
            facets = {'max_wait': 40}

        verdict = continuation.judge('OLD', type('D', (), {'offers': (late,)})(), FakeDemand())
        self.assertFalse(verdict['continue_original'])
        self.assertEqual(verdict['reason'], 'ORIGINAL_STATION_DEADLINE_MISSED')
        self.assertFalse(verdict['forecasts'][0]['meets_deadline'])

    def test_retained_when_original_still_meets_deadline(self):
        from rinsequeue.turnaround.contracts import Offer

        class FakeCandidate:
            def __init__(self, key):
                self.key = key

        on_time = Offer(FakeCandidate('OLD'), 1.0, 'X',
                        {'cycle_schedule': [{'estimated_start_min': 10}],
                         'feature': {'source': 'cycle.v2', 'reason': 'V2_MACHINE_MINUTES', 'sampled': 10}})

        class FakeDemand:
            start = 1000
            facets = {}

        verdict = continuation.judge('OLD', type('D', (), {'offers': (on_time,)})(), FakeDemand())
        self.assertTrue(verdict['continue_original'])
        self.assertEqual(verdict['reason'], 'ORIGINAL_STATION_RETAINED')
        self.assertFalse(verdict['station_switch_recommended'])


if __name__ == '__main__':
    unittest.main()
