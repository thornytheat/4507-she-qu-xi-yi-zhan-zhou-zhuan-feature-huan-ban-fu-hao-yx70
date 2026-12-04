from collections import defaultdict
from dataclasses import asdict
import re

from ..textscan import is_ideograph, map_text, normalize
from .contracts import Gloss


QUOTED = re.compile(r'"[^"\n]+"|“[^”\n]+”|「[^」\n]+」')


def encode_gloss(key, row, previous):
    return asdict(Gloss.decode(key, row, previous))


def rank(entry):
    return (entry.priority, bool(entry.catchment), bool(entry.intent), len(entry.trigger))


def compiled_rules(storage, region, use, at):
    initial = defaultdict(list)
    for row in storage.values():
        current = Gloss(**row)
        if not current.starts <= at < current.ends:
            continue
        if current.catchment not in ('', region) or current.intent not in ('', use):
            continue
        initial[current.trigger[0]].append(current)
    for choices in initial.values():
        choices.sort(key=lambda item: (tuple(-part for part in rank(item)), item.key))
    return initial


def embedded_code(release, start, end, trigger):
    if any(is_ideograph(letter) for letter in trigger):
        return False
    if start and release[start - 1].isascii() and release[start - 1].isalnum():
        return True
    if end < len(release) and release[end].isascii() and release[end].isalnum():
        return True
    return False


def rewrite(source, entries, region, intent, at, *, preserve_literal=False):
    normalized, origins = map_text(source)
    rules = compiled_rules(entries, region, intent, at)
    pending = list(QUOTED.finditer(source)) if preserve_literal else []
    cursor, previous, edits, output = 0, 0, [], []
    while cursor < len(normalized):
        chosen = None
        for term in rules.get(normalized[cursor], ()):
            stop = cursor + len(term.trigger)
            if not normalized.startswith(term.trigger, cursor) or embedded_code(normalized, cursor, stop, term.trigger):
                continue
            span = origins[cursor][0], origins[stop - 1][1]
            if not any(item.start() < span[1] and span[0] < item.end() for item in pending):
                chosen = term, stop, span
                break
        if chosen is None:
            cursor += 1
            continue
        term, cursor, (start, end) = chosen
        original = source[start:end]
        if start < previous:
            continue
        output.append(source[previous:start])
        output.append(original + ' ' + term.replacement if term.mode == 'expand' else term.replacement)
        edits.append({'rule': term.key, 'span': [start, end], 'original': original, 'replacement': term.replacement, 'mode': term.mode})
        previous = end
    output.append(source[previous:])
    return normalize(' '.join(output)), tuple(edits)
