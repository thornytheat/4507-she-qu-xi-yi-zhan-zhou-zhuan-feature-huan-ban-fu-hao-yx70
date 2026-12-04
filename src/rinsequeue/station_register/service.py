from ..storage import Fault, Projection, amend_rows
from .contracts import Card
from .postings import overlap, revise


def ensure_domain_values(stock):
    if stock['drums'] < 1 or not 3 <= stock['largest_drum_kg'] <= 65:
        raise Fault('DRUM_SPEC_INVALID', '业务属性超出登记范围')


def authorize_change(card, old):
    ensure_domain_values(card['attrs'])
    station = card['attrs']
    if station['manual_open'] > station['drums'] or station['accessible_drums'] > station['drums']:
        raise Fault('STATION_INVENTORY_CONFLICT', '预留量或无障碍设备超过机台总数')
    if old and station['district'] != old['attrs']['district']:
        raise Fault('MOVED_STATION', '跨街区迁址须建立新站点档案')


def collision(key, rows, previous):
    return None


def amendments(current, operations, settings):
    previous = current.get('rows', {})
    retired = set(current.get('retired', []))

    def decode(key, raw, old):
        card = Card.decode(key, raw, settings['attributes']).as_entry()
        authorize_change(card, old)
        return card

    rows, accepted, rejected = amend_rows(previous, operations, decode, tombstones=retired)
    revised_ids = list(accepted)
    for key in revised_ids.copy():
        problem = collision(key, rows, previous)
        if problem:
            rejected += ({'key': key, 'reason': problem, 'message': '条目与当前版本的有效窗口冲突'},)
            revised_ids.remove(key)
            if key in previous:
                rows[key] = previous[key]
            else:
                rows.pop(key, None)
    retired.update(key for key in revised_ids if key not in rows)
    postings, metrics = revise(current.get('postings', {}), previous, rows, set(revised_ids))
    return Projection({'rows': rows, 'postings': postings, 'retired': sorted(retired), 'index_delta': metrics.summary()},
                      tuple(revised_ids), rejected)


def restored(archived, present):
    retired = set(archived.get('retired', [])) | set(present.get('retired', []))
    returning = {key: card for key, card in archived['rows'].items() if key not in retired}
    previous = present['rows']
    difference = {key for key in returning.keys() | previous.keys() if previous.get(key) != returning.get(key)}
    postings, metrics = revise(present['postings'], previous, returning, difference)
    return {'rows': returning, 'postings': postings, 'retired': sorted(retired), 'index_delta': metrics.summary()}
