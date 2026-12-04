from collections import Counter
from dataclasses import dataclass

from ..textscan import scan, tokens


@dataclass(frozen=True, slots=True)
class PostingChange:
    removed_terms: int
    added_terms: int
    changed_entries: int

    def summary(self):
        return {'removed_terms': self.removed_terms, 'added_terms': self.added_terms,
                'changed_entries': self.changed_entries}


def weighted_words(card):
    score = Counter()
    for term in tokens(card['title']):
        score[term] += 4
    for alias in card['aliases']:
        for term in tokens(alias):
            score[term] += 3
    for field in ('region', 'family'):
        for term in tokens(card[field]):
            score[term] += 1
    body = Counter(piece.term for piece in scan(card['content']))
    for term, frequency in body.items():
        score[term] += min(frequency, 4)
    return dict(sorted(score.items()))


def revise(old, before, after, touched):
    lookup = dict(old)
    for term in {term for key in touched if key in before for term in weighted_words(before[key])}:
        members = {key: value for key, value in lookup.get(term, {}).items() if key not in touched}
        if members:
            lookup[term] = members
        else:
            lookup.pop(term, None)
    for key in touched:
        if key not in after:
            continue
        for term, count in weighted_words(after[key]).items():
            lookup[term] = {**lookup.get(term, {}), key: count}
    previous_terms, present_terms = old.keys(), lookup.keys()
    delta = PostingChange(len(previous_terms - present_terms), len(present_terms - previous_terms), len(touched))
    return lookup, delta


def overlap(one, two):
    return max(one['starts'], two['starts']) < min(one['ends'], two['ends'])
