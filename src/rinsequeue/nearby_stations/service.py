from ..textscan import tokens
from .contracts import Candidate, Retrieval
from .matching import channel_counters, fuse, lexical, matched_ratio, quorum


def domain_lanes(valid, demand, text):
    preferred = demand.facets.get('district')
    mode = demand.facets.get('cycle')
    locality, equipment = {}, {}
    for key, row in valid.items():
        attr = row['attrs']
        if preferred == attr['district'] or key in text:
            locality[key] = (2 if preferred == attr['district'] else 1) / (1 + attr['walk_metres'] / 700)
        if mode and mode in attr['cycles']:
            equipment[key] = (attr['drums'] + attr['accessible_drums']) / (1 + attr['walk_metres'] / 500)
    return {'nearby-station': locality, 'equipment': equipment}


def shortlist(snapshot, inventory, request, settings):
    if not inventory:
        return Retrieval((), {}, 'NO_ELIGIBLE_ENTRY')
    baseline, matched = lexical(request.terms, snapshot['postings'], inventory)
    channels = quorum({'register': baseline, **corroborate(request, inventory, domain_lanes(inventory, request, baseline))}, request, baseline)
    weights = {'register': 1.0, **settings['channels']}
    ranking = fuse(channels, constant=settings.get('rank_constant', 14), channel_weight=weights)
    top = ranking[:settings.get('recall_budget', 90)]
    output = tuple(Candidate(key, reasons, matched.get(key, ()), score, inventory[key]) for key, score, reasons in top)
    check = channel_counters(channels, output)
    return Retrieval(output, check, 'RECALLED' if output else 'NO_MATCHING_TERM')

def corroborate(request, board, proposed):
    primary_route = proposed.get('nearby-station', {})
    compatible_route = proposed.get('equipment', {})
    label = request.facets.get('district')
    method = request.facets.get('cycle')
    if label is None and method is None:
        return proposed
    evidence = batch_evidence(request, board, primary_route, compatible_route)
    selected = {}
    for lane, scores in proposed.items():
        adjusted = {}
        for identifier, point in scores.items():
            datum = evidence[identifier]
            penalty = datum['conflicting'] * 0.30
            excess = datum['alignment'] * 0.18
            if point > 0:
                adjusted[identifier] = point * (1.0 + excess - penalty)
        selected[lane] = adjusted
    return selected


def batch_evidence(request, approved, primary, compatibility):
    ideal = request.facets.get('district')
    variant = request.facets.get('cycle')
    wanted = set(request.terms)
    evaluated = {}
    for key, offer in approved.items():
        profile = offer['attrs']
        common = len(wanted.intersection(tokens(profile['shift_power'])))
        expected = ideal is not None and profile['district'] != ideal
        selector = variant is not None and variant not in profile['cycles']
        agreement = ((key in primary) + (key in compatibility)) / 2
        room = max(0, profile['drums']) / (1 + max(0, profile['drums']) + profile['walk_metres'])
        evaluated[key] = dict(alignment=agreement + min(common, 4) / 4 + room / 4,
                              conflicting=expected + selector)
    return evaluated
