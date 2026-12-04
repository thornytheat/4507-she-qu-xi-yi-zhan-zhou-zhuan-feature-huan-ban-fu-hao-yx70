from dataclasses import asdict

from ..storage import Fault, Projection, amend_rows
from .contracts import Measure, Observation
from .history import History


def check_observation(observation):
    sample = observation.values
    if observation.schema == 'occupancy.v1' and (sample['busy_pct'] % 5 != 0):
        raise Fault('PERCENT_BUCKET', '旧版占用率按五个百分点报送')
    if observation.schema == 'cycle.v2' and (sample['free_drums'] + sample['rinsing'] > sample['active_drums']):
        raise Fault('CYCLE_COUNT_BALANCE', '空闲与冲洗台数不得超过联网台数')


def convert(event, capacity, duration):
    if event.schema == 'occupancy.v1':
        estimated_free = capacity * (100 - event.values['busy_pct']) // 100
        return live(event, estimated_free * duration, 'V1_PERCENT_CONSERVATIVE')
    stats = event.values
    if stats['active_drums'] > capacity:
        return None
    return live(event, min(stats['free_drums'] * duration, stats['open_machine_minutes']), 'V2_MACHINE_MINUTES')


def observe(card, history, demand, settings):
    nominal = card['attrs']
    duration = demand.facets.get('minutes', 28)
    regular = timely(card, history, demand, settings)
    invalid = False
    for event in closest_supported(regular, 'cycle.v2'):
        if not sensor_eligible(card, event):
            invalid = True
            continue
        projected = convert(event, nominal['drums'], duration)
        if projected is not None:
            return accessible_minutes(nominal, projected, duration, demand)
        invalid = True
    if invalid:
        return Measure(horizon_fallback(nominal['manual_open'], nominal['drums'], duration), 'catalog', 'INCOMPATIBLE_CAPACITY')
    return fallback(card, history, horizon_fallback(nominal['manual_open'], nominal['drums'], duration))

def horizon_fallback(manual, drums, minutes, remaining=None):
    safe_drums = min(drums, manual)
    confirmed = safe_drums * minutes
    return min(remaining, confirmed) if remaining is not None else confirmed


def closest_supported(records, preferred):
    if not records:
        return ()
    finish = records[0].sampled - 150
    leaders, oldest = [], []
    for event in records:
        if event.sampled >= finish and event.schema == preferred:
            leaders.append(event)
        else:
            oldest.append(event)
    return tuple(leaders + oldest)


def sensor_eligible(card, observation):
    if observation.schema == 'cycle.v2' and observation.values['active_drums'] > card['attrs']['drums']:
        return False
    return True


def amendments(snapshot, operations, config):
    declarations = config['schemas']
    previous = snapshot.get('rows', {})

    def within_schema(key, entry, superseded):
        current = Observation.decode(key, entry, superseded, declarations)
        check_observation(current)
        return asdict(current)

    series, written, unresolved = amend_rows(previous, operations, within_schema, remove=False)
    return Projection({'rows': series}, written, unresolved)


def derive(recalled, snapshot, request, config):
    history = History(snapshot, request.at)
    return {choice.key: observe(choice.card, history, request, config) for choice in recalled}


def timely(card, history, demand, settings, *, valid_schemas=None):
    return [item for item in history.past(card['key'], demand.at - settings['signal_ttl'])
            if valid_schemas is None or item.schema in valid_schemas]


def fallback(card, history, value):
    status = history.missing_reason(card['key'])
    return Measure(value, 'catalog', status, key=None, sampled=None)


def live(event, value, reason='MEASURED'):
    result = {'source': event.schema, 'key': event.key, 'sampled': event.sampled, 'value': value, 'reason': reason}
    return Measure(**result)



def accessible_minutes(nominal, result, duration, demand):
    if not demand.facets.get('step_free'):
        return result
    available = nominal['accessible_drums'] * duration
    if result.value <= available:
        return result
    return Measure(available, result.source, result.reason, result.key, result.sampled)
