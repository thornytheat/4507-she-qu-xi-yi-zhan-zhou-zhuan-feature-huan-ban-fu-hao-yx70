from collections import defaultdict
from math import log1p

from .contracts import lane_order


def lexical(terms, postings, valid):
    strength = defaultdict(float)
    matches = defaultdict(list)
    count = len(valid)
    for word in terms:
        matching = [(key, weight) for key, weight in postings.get(word, {}).items() if key in valid]
        if not matching:
            continue
        weight = log1p((count - len(matching) + 0.5) / (len(matching) + 0.5))
        for key, tf in matching:
            strength[key] += weight * (2.2 * tf) / (1.2 + tf)
            matches[key].append(word)
    return dict(strength), {key: tuple(value) for key, value in matches.items()}


def fuse(lanes, *, constant, channel_weight):
    strengths, evidence = defaultdict(float), defaultdict(list)
    for name, entries in lanes.items():
        if channel_weight[name] <= 0:
            continue
        for index, key in enumerate(lane_order(entries), 1):
            strengths[key] += channel_weight[name] / (index + constant)
            evidence[key].append((name, index))
    order = sorted(strengths, key=lambda key: (-strengths[key], -len(evidence[key]), key))
    return [(key, strengths[key], tuple(evidence[key])) for key in order]


def matched_ratio(have, need):
    accepted = set(have)
    wanted = set(need)
    return len(accepted & wanted) / len(wanted) if wanted else 0.0


def quorum(lanes, demand, raw):
    if demand.facets:
        return lanes
    retained = {}
    for channel, items in lanes.items():
        retained[channel] = {record: weight for record, weight in items.items()
                             if channel == 'register' or record in raw}
    return retained


def channel_counters(lanes, answer):
    employed = {name: 0 for name in lanes}
    for option in answer:
        for name, _ in option.ranks:
            employed[name] += 1
    return {name: {'qualified': len(scored), 'selected': employed[name]} for name, scored in lanes.items()}
