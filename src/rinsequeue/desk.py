from time import time
import json

from .operations import Operations
from .settings import configuration, default_sample, read
from .storage import CHANNELS, Database, Fault, fingerprint, integer, record, string
from .cycle_constraints.contracts import Reader
from .cycle_constraints.service import live_window, restrict
from .turnaround.service import decide
from .wash_query.service import prepare
from .station_advice import service as slips
from .station_advice import recheck as continuation
from .nearby_stations.service import shortlist
from .load_features.service import derive


class SearchDesk:
    def __init__(self, db_path, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = configuration()
        self.store = Database(db_path)
        self.operations = Operations(self.settings)

    def seed(self, file=None):
        with self.store.transaction(write=True) as ledger:
            return self.operations.seed(ledger, read(file or default_sample()))

    def apply(self, action, payload):
        with self.store.transaction(write=True) as ledger:
            return self.operations.apply(ledger, action, payload)

    def editions(self, channel=None):
        if channel is not None and channel not in CHANNELS:
            raise Fault('UNKNOWN_CHANNEL', '未登记的变更册', 404)
        with self.store.transaction(read=True) as ledger:
            return {name: ledger.chronology(name) for name in ((channel,) if channel else CHANNELS)}

    @staticmethod
    def views(ledger, at):
        current = {name: ledger.edition(name, at=at) for name in CHANNELS}
        if any(value is None for value in current.values()):
            raise Fault('NO_ACTIVE_EDITION', '查询时刻之前尚无已生效的版本', 409)
        return current

    def binding(self, current, reader, now):
        marker = live_window(current['catalog'].data['rows'], current['policy'].data, reader, now) if self.settings.get('confidential') else ''
        return slips.Binding.for_editions(current, window=marker)

    def _pipeline(self, ledger, raw, reader, now, clock, live, current):
        """以给定查询时刻跑一遍完整业务链路，返回裁决所需的中间产物。

        观测的可见上界由 ``derive`` 内的 ``History`` 按查询时刻截断，晚于该时刻
        采样或到达的样本不会进入本次预测。
        """
        confidential = self.settings.get('confidential', False)
        request_as_of = now if confidential else clock
        prior_id = raw.get('prior')
        if prior_id is not None:
            if not confidential:
                raise Fault('UNSUPPORTED_CONTEXT', '本查询接口处理单次独立请求')
            prior_id = string(prior_id, 'prior', 90)
        previous, status = slips.previous(ledger, prior_id, reader, live)
        snapshots = self.views(ledger, request_as_of)
        snapshots['policy'] = current['policy']
        rows = snapshots['catalog'].data
        if not confidential and current['catalog'].revision != snapshots['catalog'].revision:
            retired = set(current['catalog'].data['retired'])
            rows = {**rows, 'rows': {key: entry for key, entry in rows['rows'].items() if key not in retired}}
        demand = prepare({**raw, 'at': request_as_of}, clock=now, dictionary=snapshots['dictionary'].data,
                         settings=self.settings, prior=previous, prior_status=status)
        permitted = restrict(rows['rows'], snapshots['policy'].data, demand, reader, now,
                             confidential=confidential)
        retrieved = shortlist(rows, permitted.valid, demand, self.settings)
        measures = derive(retrieved.ordered, snapshots['signals'].data, demand, self.settings)
        selection = decide(retrieved, demand, measures, self.settings, reader)
        return demand, snapshots, permitted, retrieved, measures, selection

    def query(self, body, reader=Reader()):
        raw = record(body)
        now = self.clock()
        clock = integer(raw.get('at', now), 'at')
        if clock > now:
            raise Fault('FUTURE_QUERY', '查询时间不能晚于服务接收时间')
        key = slips.request_key(raw)
        with self.store.transaction(write=True) as ledger:
            current = self.views(ledger, now)
            live = self.binding(current, reader, now)
            cached = slips.retry(ledger, key, raw, reader, live)
            if cached is not None:
                return cached
            demand, snapshots, permitted, retrieved, measures, selection = self._pipeline(
                ledger, raw, reader, now, clock, live, current)
            body = slips.payload(key, demand, snapshots, live, permitted, retrieved, measures, selection, self.settings)
            return slips.persist(ledger, key, raw, reader, live, body, now)

    def recheck(self, identifier, body, reader=Reader()):
        """凭既有回执在当前查询时刻复算，给出这趟是否续用原站建议。

        原始回执在签发时已原样固化，本方法只读取其中的请求与版次指纹，不覆盖
        历史；换版后的机台特征通过当前版次重新参与预测。
        """
        submission = record(body)
        now = self.clock()
        clock = integer(submission.get('at', now), 'at')
        if clock > now:
            raise Fault('FUTURE_QUERY', '查询时间不能晚于服务接收时间')
        follow_key = slips.request_key({'id': f'{identifier}:recheck:{clock}'})
        with self.store.transaction(write=True) as ledger:
            current = self.views(ledger, now)
            live = self.binding(current, reader, now)
            issued = continuation.stored_receipt(ledger, identifier, reader)
            document = json.loads(issued['body'])
            trace = document.get('trace') or {}
            embedded = trace.get('request')
            if not embedded:
                raise Fault('RECEIPT_NOT_RECHECKABLE', '这张回执未固化签发请求，无法续用复算', 409)
            original_raw = json.loads(embedded)
            follow_up = {key: value for key, value in original_raw.items() if key != 'id'}
            follow_up['at'] = clock
            if 'start' not in follow_up:
                follow_up['start'] = document['query'].get('at', clock)
            # 同一回执、同一复算时刻的重复请求直接回放已签发结果，保证幂等。
            cached = slips.retry(ledger, follow_key, follow_up, reader, live)
            if cached is not None:
                return cached
            demand, snapshots, permitted, retrieved, measures, selection = self._pipeline(
                ledger, follow_up, reader, now, clock, live, current)
            original_key = continuation.original_station_key(document)
            verdict = continuation.judge(original_key, selection, demand)
            evidence = slips.phase_statistics(permitted, retrieved, measures, self.settings)
            result = {
                'id': follow_key,
                'form': 'continuation_recheck',
                'recheck_at': now,
                'query_at': clock,
                'query': demand.summary(),
                'decision': selection.summary(),
                'continuation': verdict,
                'live_binding': live.digest(),
                'binding': continuation.binding_move(issued['live_fingerprint'], live),
                'editions': slips.Binding.for_editions(current).summary(),
                'evidence': evidence,
                'station_queue': [offer.summary() for offer in selection.offers],
                'original_receipt': {
                    'id': identifier,
                    'issued_at': issued['issued'],
                    'original_station': original_key,
                    'result_digest': (document.get('trace') or {}).get('result_digest'),
                },
            }
            return slips.persist(ledger, follow_key, follow_up, reader, live, result, now)

    def receipt(self, identifier, reader=Reader()):
        with self.store.transaction(read=True) as ledger:
            now = self.clock()
            return slips.readback(ledger, identifier, reader, self.binding(self.views(ledger, now), reader, now))
