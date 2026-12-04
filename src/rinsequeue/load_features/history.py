from collections import defaultdict
from heapq import merge

from .contracts import Observation


class History:
    def __init__(self, snapshot, as_of):
        self.current = defaultdict(dict)
        self.waiting = set()
        for key, entry in snapshot.get('rows', {}).items():
            subject = entry['subject']
            if entry['sampled'] > as_of or entry['arrived'] > as_of:
                self.waiting.add(subject)
                continue
            container = self.current[subject].setdefault(entry['schema'], [])
            container.append((entry['sampled'], entry['arrived'], key, entry))
        for versions in self.current.values():
            for rows in versions.values():
                rows.sort(key=lambda event: (-event[0], -event[1], event[2]))

    def available(self, subject):
        feeds = self.current.get(subject, {})
        combined = merge(*feeds.values(), key=lambda entry: (-entry[0], -entry[1], entry[2]))
        return [Observation(**row[-1]) for row in combined]

    def past(self, subject, horizon):
        observations = self.available(subject)
        for index, sample in enumerate(observations):
            if sample.sampled < horizon:
                return observations[:index]
        return observations

    def missing_reason(self, subject):
        if subject not in self.current:
            return 'SIGNAL_NOT_YET_ARRIVED' if subject in self.waiting else 'SIGNAL_MISSING'
        return 'SIGNAL_EXPIRED'
