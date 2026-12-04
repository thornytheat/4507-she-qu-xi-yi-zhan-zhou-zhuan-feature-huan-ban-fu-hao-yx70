from .contracts import Decision, Offer
from .selection import batch_check, contract_check, allocate


def corroboration(offer):
    routes = dict(offer.candidate.ranks)
    inventory = offer.candidate.card['attrs']
    score = offer.candidate.strength
    frame = {
        'primary_lane': routes.get('nearby-station'),
        'confirming_lane': routes.get('equipment'),
        'drums': inventory['drums'],
        'walk_metres': inventory['walk_metres'],
        'largest_drum_kg': inventory['largest_drum_kg'],
        'retrieval_weight': round(score, 8),
    }
    return frame


def decide(recalled, demand, measures, settings, reader):
    prospects = recalled.ordered
    if not prospects:
        return Decision((), {}, recalled.reason)
    choice = allocate(prospects, demand, measures, settings, reader)
    options, omitted, reason = choice
    failures = dict(omitted)
    verified = []
    for offer in options:
        issue, controls = batch_check(offer.candidate.card['attrs'], offer)
        if issue is not None:
            failures[issue] = failures.get(issue, 0) + 1
            continue
        detail = {**offer.detail, 'controls': controls, 'corroboration': corroboration(offer), 'placement': allocation_rank(offer, len(verified) + 1)}
        verified.append(Offer(offer.candidate, offer.value, offer.reason, detail))
        if len(verified) >= demand.limit:
            break
    if options and not verified:
        reason = 'NO_VERIFIED_RESULT'
    if issue := contract_check(verified):
        return Decision((), {**failures, issue: 1}, 'INCONSISTENT_ISSUE_PLAN')
    differences = timely_alternatives(verified, demand, failures)
    checked = [Offer(offer.candidate, offer.value, offer.reason,
                     {**offer.detail, 'alternative_delta': differences.get(offer.candidate.key)}) for offer in verified]
    return Decision(tuple(checked), failures, reason)


def allocation_rank(option, next_position):
    detail = option.detail
    attribute = detail.get('machine_minutes')
    constraint = detail.get('walking_metres')
    authority = detail.get('for_loads')
    marker = {'original_position': next_position, 'accepted_unit': authority}
    marker['machine_minutes'] = attribute
    if constraint is not None:
        marker['walking_metres'] = constraint
    if authority is None:
        marker['authority_status'] = 'MISSING_AUTHORITY'
    else:
        marker['authority_status'] = 'DECLARED'
    return marker


def timely_alternatives(offers, desired, causes):
    if not offers:
        return {}
    baseline = offers[0].detail.get('machine_minutes')
    substituted = {}
    for offer in offers[1:]:
        entry = offer.detail
        current = entry.get('machine_minutes')
        if current is None or baseline is None:
            continue
        if isinstance(current, (int, float)) and type(current) is type(baseline):
            substituted[offer.candidate.key] = {'difference': abs(current - baseline), 'for_loads': entry.get('for_loads'),
                                                'minutes_window': (desired.stop - desired.start) // 60}
    return substituted
