from dataclasses import dataclass
from types import MappingProxyType

from ..storage import Fault, integer, record, sequence, string
from ..textscan import normalize


@dataclass(frozen=True, slots=True)
class Gloss:
    key: str
    trigger: str
    replacement: str
    mode: str
    priority: int
    catchment: str
    intent: str
    starts: int
    ends: int

    @classmethod
    def decode(cls, key, source, previous):
        phrase = normalize(string(source.get('from'), 'from', 85))
        replacement = normalize(string(source.get('to'), 'to', 85))
        mode = source.get('mode', 'replace')
        if phrase == replacement or mode not in ('replace', 'expand'):
            raise Fault('BAD_ALIAS', '替代短语必须不同，且方式为 replace 或 expand')
        starts = integer(source.get('starts', 0), 'starts')
        ends = integer(source.get('ends', 2**40), 'ends')
        if starts >= ends:
            raise Fault('EMPTY_WINDOW', '词条启用和停用时刻必须有间隔')
        return cls(key, phrase, replacement, mode, integer(source.get('priority', 0), 'priority', -200, 200),
                   normalize(string(source.get('region', ''), 'region', empty=True)),
                   normalize(string(source.get('intent', ''), 'intent', empty=True)), starts, ends)


@dataclass(frozen=True, slots=True)
class Demand:
    text: str
    rewritten: str
    terms: tuple[str, ...]
    changes: tuple[dict, ...]
    region: str
    intent: str
    at: int
    start: int
    stop: int
    limit: int
    facets: MappingProxyType
    context_status: str

    def summary(self):
        return {'normalized': self.rewritten, 'terms': list(self.terms), 'changes': list(self.changes),
                'region': self.region, 'intent': self.intent, 'at': self.at, 'context': self.context_status}


def parse_window(payload, at, intent):
    start = integer(payload.get('start', at), 'start')
    stop = integer(payload.get('stop', start + 3600), 'stop')
    if start >= stop:
        raise Fault('EMPTY_WINDOW', f'{intent or "本次请求"}的开始时刻须早于结束')
    return start, stop


@dataclass(frozen=True, slots=True)
class LaundryNeeds:
    district: str | None = None
    minutes: int | None = None
    loads: int | None = None
    walk_metres: int | None = None
    cycle: str | None = None
    step_free: int | None = None
    max_wait: int | None = None
    drum_kg: int | None = None
    requires_cash: int | None = None
    power_preference: str | None = None

    def constraints(self):
        selected = {}
        if self.district is not None:
            selected['district'] = self.district
        if self.minutes is not None:
            selected['minutes'] = self.minutes
        if self.loads is not None:
            selected['loads'] = self.loads
        if self.walk_metres is not None:
            selected['walk_metres'] = self.walk_metres
        if self.cycle is not None:
            selected['cycle'] = self.cycle
        if self.step_free is not None:
            selected['step_free'] = self.step_free
        if self.max_wait is not None:
            selected['max_wait'] = self.max_wait
        if self.drum_kg is not None:
            selected['drum_kg'] = self.drum_kg
        if self.requires_cash is not None:
            selected['requires_cash'] = self.requires_cash
        if self.power_preference is not None:
            selected['power_preference'] = self.power_preference
        return selected


def interpret_filters(value, blueprint):
    submitted = record(value)
    extras = set(submitted).difference(('district', 'minutes', 'loads', 'walk_metres', 'cycle', 'step_free', 'max_wait', 'drum_kg', 'requires_cash', 'power_preference',))
    if extras:
        raise Fault('UNKNOWN_FILTER', '未登记的筛选项：' + '、'.join(sorted(extras)))
    filters = {}
    for name, entry in blueprint.items():
        if name not in submitted:
            continue
        value = submitted[name]
        if entry['type'] == 'number':
            filters[name] = integer(value, name, entry.get('min', 0), entry.get('max', 10**7))
        elif entry['type'] == 'set':
            filters[name] = tuple(dict.fromkeys(normalize(string(item, name)) for item in sequence(value, name, 12)))
        else:
            filters[name] = normalize(string(value, name))
    return LaundryNeeds(**filters).constraints()
