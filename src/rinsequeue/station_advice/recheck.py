"""到站后续用裁决。

居民照回执出门后，可凭既有回执在新的查询时刻复算：使用换版后的机台特征重新
预测开洗时间，并判断原站建议是否仍然赶得上约定的开洗时限。晚于查询时刻采样或
到达的观测由 ``History`` 自动排除；签发时的原始回执原样保留，本模块只读出证据，
不改写历史。
"""
from dataclasses import dataclass

from ..storage import Fault
from .audit import owner_hash


def stored_receipt(database, identifier, reader):
    """只按回执归属读取已签发证据，不要求当前版次仍然匹配。

    续用查询的前提恰恰是版次可能已经换版，因此这里不做 ``live_binding`` 校验，
    仅确认回执存在且属于当前身份；版次差异通过返回的绑定指纹另行汇报。
    """
    record = database.receipt(identifier)
    if record is None or record['audience'] != owner_hash(reader):
        raise Fault('RECEIPT_MISSING', '访问凭据对当前回执无效', 404)
    return record


def original_station_key(document):
    queue = document.get('station_queue') or ()
    if not queue:
        return None
    head = queue[0]
    return head.get('key') or head.get('source_id') or head.get('id')


def deadline_for(demand):
    """约定的开洗时限（UTC Unix 秒）。

    以请求的可服务窗口起点为基准，叠加可接受的最长等候分钟数。
    """
    maximum_wait = demand.facets.get('max_wait', 40)
    return demand.start + maximum_wait * 60


def first_start_minutes(offer):
    schedule = offer.detail.get('cycle_schedule') or ()
    if not schedule:
        return None
    return min(round_['estimated_start_min'] for round_ in schedule)


@dataclass(frozen=True, slots=True)
class StationForecast:
    key: str
    estimated_start_at: int | None
    deadline_at: int
    meets_deadline: bool
    source: str
    reason: str
    sampled: int | None

    def summary(self):
        return {
            'key': self.key,
            'estimated_start_at': self.estimated_start_at,
            'deadline_at': self.deadline_at,
            'meets_deadline': self.meets_deadline,
            'feature': {'source': self.source, 'reason': self.reason, 'sampled': self.sampled},
        }


def forecast_offer(offer, demand):
    deadline = deadline_for(demand)
    start_offset = first_start_minutes(offer)
    estimated_start = None if start_offset is None else demand.start + start_offset * 60
    feature = offer.detail.get('feature') or {}
    return StationForecast(
        offer.candidate.key,
        estimated_start,
        deadline,
        estimated_start is not None and estimated_start <= deadline,
        feature.get('source', 'unknown'),
        feature.get('reason', 'UNKNOWN'),
        feature.get('sampled'),
    )


def judge(original_key, decision, demand):
    """对比原站与当前队列，给出续用裁决。"""
    forecasts = tuple(forecast_offer(offer, demand) for offer in decision.offers)
    by_key = {item.key: item for item in forecasts}
    current = by_key.get(original_key) if original_key is not None else None

    if current is None:
        outcome, reason = False, 'ORIGINAL_STATION_UNAVAILABLE'
    elif not current.meets_deadline:
        outcome, reason = False, 'ORIGINAL_STATION_DEADLINE_MISSED'
    else:
        outcome, reason = True, 'ORIGINAL_STATION_RETAINED'

    preferred = forecasts[0].key if forecasts else None
    return {
        'continue_original': outcome,
        'reason': reason,
        'original_station': original_key,
        'recommended_station': preferred,
        'station_switch_recommended': bool(preferred and preferred != original_key),
        'forecasts': [item.summary() for item in forecasts],
    }


def binding_move(issued_fingerprint, live):
    return {
        'issued_binding': issued_fingerprint,
        'live_binding': live.digest(),
        'edition_changed': issued_fingerprint != live.digest(),
    }
