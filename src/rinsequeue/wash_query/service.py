from types import MappingProxyType


from ..storage import Fault, Projection, amend_rows, integer, string
from ..textscan import normalize, tokens
from .contracts import Demand, interpret_filters, parse_window
from .phrases import encode_gloss, rewrite


def refine(raw, rewritten, facets, prior):
    filters = dict(facets)
    if '快洗' in raw and 'minutes' not in filters:
        filters['minutes'] = 22
    if '低温' in raw and 'cycle' not in filters:
        filters['cycle'] = 'cold'
    return filters, ('空闲',) if '免排队' in rewritten else ()


def amendments(current, operations):
    original = current.get('rows', {})
    updated, accepted, rejected = amend_rows(original, operations, encode_gloss)
    offered = len(updated)
    if offered > 1000:
        raise Fault('VOCABULARY_LIMIT', '当前报码和简称的词表上限为 1000 条')
    return Projection({'rows': updated}, accepted, rejected)


def prepare(source, *, clock, dictionary, settings, prior=None, prior_status='none'):
    moment = integer(source.get('at', clock), 'at')
    area = normalize(string(source.get('region', ''), 'region', empty=True))
    action = normalize(string(source.get('intent', settings['intent']), 'intent', 32))
    original = string(source.get('text'), 'text', 420)
    pickup, release = parse_window(source, moment, action)
    canonical_query, substitutions = rewrite(original, dictionary['rows'] if 'rows' in dictionary else {}, area,
                                             action, moment, preserve_literal=settings.get('literal_names', False))
    demands = interpret_filters(source.get('filters', {}), settings['filters'])
    constraints, aliases = refine(original, canonical_query, demands, prior)
    terms = tuple(dict.fromkeys((*tokens(canonical_query), *aliases)))[:90]
    if len(terms) == 0:
        raise Fault('EMPTY_QUERY', '请输入一个完整的设备、场地或操作名称')
    limit = integer(source.get('limit', 5), 'limit', 1, 20)
    return Demand(original, canonical_query, terms, substitutions, area, action, moment, pickup, release, limit,
                  MappingProxyType(constraints), prior_status)
