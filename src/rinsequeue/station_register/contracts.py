from dataclasses import asdict, dataclass

from ..storage import Fault, integer, record, sequence, string
from ..textscan import normalize


@dataclass(frozen=True, slots=True)
class Card:
    key: str
    title: str
    content: str
    aliases: tuple[str, ...]
    region: str
    family: str
    source: str
    starts: int
    ends: int
    roles: tuple[str, ...]
    attrs: dict

    @classmethod
    def decode(cls, key, raw, fields):
        start = integer(raw.get('starts'), 'starts')
        end = integer(raw.get('ends'), 'ends')
        if start >= end:
            raise Fault('EMPTY_WINDOW', '目录条目须有独立的开始与结束时刻')
        aliases = sequence(raw.get('aliases', []), 'aliases', 26)
        roles = sequence(raw.get('roles', ['public']), 'roles', 12)
        if not roles:
            raise Fault('EMPTY_AUDIENCE', '条目须明确声明公开或允许的身份')
        return cls(key, string(raw.get('title'), 'title', 145),
                   string(raw.get('content'), 'content', 6400),
                   tuple(dict.fromkeys(string(alias, 'alias', 85) for alias in aliases)),
                   normalize(string(raw.get('region'), 'region', 65)),
                   normalize(string(raw.get('family'), 'family', 65)),
                   normalize(string(raw.get('source'), 'source', 65)), start, end,
                   tuple(sorted({normalize(string(role, 'role', 40)) for role in roles})),
                   WashStation.from_wire(raw.get('attrs'), fields).to_wire())

    def as_entry(self):
        result = asdict(self)
        result['aliases'] = list(result['aliases'])
        result['roles'] = list(result['roles'])
        return result


@dataclass(frozen=True, slots=True)
class WashStation:
    district: str
    drums: int
    manual_open: int
    accessible_drums: int
    walk_metres: int
    cycles: tuple[str, ...]
    largest_drum_kg: int
    operator_payment: str
    shift_power: str

    @classmethod
    def from_wire(cls, row, spec):
        fields = record(row)
        unknown = fields.keys() - spec.keys()
        if unknown:
            raise Fault('UNKNOWN_ATTRIBUTE', '含有该业务登记册未声明的字段：' + ', '.join(sorted(unknown)))
        return cls(
            district=normalize(string(fields.get('district'), 'district', 92)),
            drums=integer(fields.get('drums'), 'drums', spec['drums']['min'], spec['drums']['max']),
            manual_open=integer(fields.get('manual_open'), 'manual_open', spec['manual_open']['min'], spec['manual_open']['max']),
            accessible_drums=integer(fields.get('accessible_drums'), 'accessible_drums', spec['accessible_drums']['min'], spec['accessible_drums']['max']),
            walk_metres=integer(fields.get('walk_metres'), 'walk_metres', spec['walk_metres']['min'], spec['walk_metres']['max']),
            cycles=normalized_set(fields.get('cycles'), 'cycles'),
            largest_drum_kg=integer(fields.get('largest_drum_kg'), 'largest_drum_kg', spec['largest_drum_kg']['min'], spec['largest_drum_kg']['max']),
            operator_payment=normalize(string(fields.get('operator_payment'), 'operator_payment', 92)),
            shift_power=normalize(string(fields.get('shift_power'), 'shift_power', 92)),
        )

    def to_wire(self):
        return {
            'district': self.district,
            'drums': self.drums,
            'manual_open': self.manual_open,
            'accessible_drums': self.accessible_drums,
            'walk_metres': self.walk_metres,
            'cycles': list(self.cycles),
            'largest_drum_kg': self.largest_drum_kg,
            'operator_payment': self.operator_payment,
            'shift_power': self.shift_power,
        }


def normalized_set(values, label):
    allowed = {normalize(string(item, label, 85)) for item in sequence(values, label, 16)}
    return tuple(sorted(allowed))
