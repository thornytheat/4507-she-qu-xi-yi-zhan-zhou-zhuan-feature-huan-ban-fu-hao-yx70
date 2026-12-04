from ..storage import Projection, amend_rows, fingerprint
from .eligibility import GateResult, denial, encode, permissions


def domain_limit(station, card, demand):
    filter_ = demand.facets
    if filter_.get('cycle') and filter_['cycle'] not in station['cycles']:
        return 'CYCLE_UNAVAILABLE'
    if filter_.get('step_free', 0) and not station['accessible_drums']:
        return 'NO_ACCESSIBLE_DRUM'
    if filter_.get('walk_metres', 1600) < station['walk_metres']:
        return 'WALK_LIMIT'
    return specialist_review(station, card, demand)


def specialist_review(station, card, demand):
    shape = demand.facets
    if shape.get('drum_kg') and station['largest_drum_kg'] < shape['drum_kg']:
        return 'DRUM_LOAD_LIMIT'
    if shape.get('requires_cash') and station['operator_payment'] == 'card-only':
        return 'CASH_UNAVAILABLE'
    needs_power = shape.get('power_preference')
    if needs_power is not None and station['shift_power'] != needs_power:
        return 'POWER_PROGRAM'
    return None


def amendments(current, changes):
    new_state, applied, discarded = amend_rows(current.get('rows', {}), changes, encode)
    return Projection(dict(rows=new_state), applied, discarded)


def restrict(entries, register, request, subject, now, *, confidential=False):
    granted, indexed = permissions(register.get('rows', {}), subject, now)
    accepted, declined = {}, {}
    for identifier, item in entries.items():
        reason = denial(item, request, subject, granted, indexed, now)
        if confidential and not (item['starts'] <= now < item['ends']):
            reason = reason or 'DOCUMENT_EXPIRED'
        reason = reason or domain_limit(item['attrs'], item, request)
        (declined if reason else accepted)[identifier] = reason or item
    return GateResult(accepted, declined, restriction_summary(request, declined))


def live_window(rows, policy, reader, clock):
    scopes, banned = permissions(policy.get('rows', {}), reader, clock)
    rules = sorted(rule.key for group in banned.values() for rule in group if rule.starts <= clock < rule.ends)
    visible = [entry['key'] for entry in rows.values() if entry['starts'] <= clock < entry['ends']
               and (not entry['attrs'].get('scope') or entry['attrs']['scope'] in scopes)
               and any(role in reader.roles for role in entry['roles'])]
    return fingerprint([sorted(visible), rules, sorted(scopes)])


def restriction_summary(request, verdict):
    facets = ('drum_kg', 'requires_cash', 'power_preference',)
    active = {item: request.facets[item] for item in facets if item in request.facets}
    return {'additional_filters': active,
             'evaluated': len(verdict),
            'primary_rejections': sum(reason == 'CYCLE_UNAVAILABLE' for reason in verdict.values()),
            'requested_drum_kg': request.facets.get('drum_kg'),
            'window_seconds': request.stop - request.start,
            'window_start': request.start,
            'window_stop': request.stop,
            'outside_requested_window': sum(value == 'OUTSIDE_WINDOW' for value in verdict.values())}
