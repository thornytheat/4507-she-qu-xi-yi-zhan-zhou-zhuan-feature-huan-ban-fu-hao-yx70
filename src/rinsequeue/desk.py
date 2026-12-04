from time import time

from .operations import Operations
from .settings import configuration, default_sample, read
from .storage import CHANNELS, Database, Fault, fingerprint, integer, record, string
from .cycle_constraints.contracts import Reader
from .cycle_constraints.service import live_window, restrict
from .turnaround.service import decide
from .wash_query.service import prepare
from .station_advice import service as slips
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

    def query(self, body, reader=Reader()):
        raw = record(body)
        now = self.clock()
        clock = integer(raw.get('at', now), 'at')
        if clock > now:
            raise Fault('FUTURE_QUERY', '查询时间不能晚于服务接收时间')
        confidential = self.settings.get('confidential', False)
        request_as_of = now if confidential else clock
        key = slips.request_key(raw)
        with self.store.transaction(write=True) as ledger:
            current = self.views(ledger, now)
            live = self.binding(current, reader, now)
            cached = slips.retry(ledger, key, raw, reader, live)
            if cached is not None:
                return cached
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
            body = slips.payload(key, demand, snapshots, live, permitted, retrieved, measures, selection, self.settings)
            return slips.persist(ledger, key, raw, reader, live, body, now)

    def receipt(self, identifier, reader=Reader()):
        with self.store.transaction(read=True) as ledger:
            now = self.clock()
            return slips.readback(ledger, identifier, reader, self.binding(self.views(ledger, now), reader, now))
