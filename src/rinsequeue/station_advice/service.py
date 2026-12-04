from dataclasses import dataclass, field
from hashlib import sha256
import json
from ..storage import Fault, canonical, fingerprint
from .audit import Validated, load, owner_hash, previous, retry, versions
from .contracts import Binding, request_key


@dataclass
class Slip:
    identity: str
    input: object
    handled: dict
    live: Binding
    evidence: dict = field(default_factory=dict)

    def materialize(self, registry, result, output):
        return {**output, 'id': self.identity, 'query': self.input.summary(),
                'editions': Binding.for_editions(registry).summary(), 'decision': self.handled,
                'version_record': versions(registry, self.live), 'live_binding': self.live.digest(),
                'evidence': self.evidence, 'station_queue': result}


def phase_statistics(gates, discovery, reading, settings):
    passage = {'retrieval': discovery.stats()}
    if settings.get('confidential'):
        return dict(passage, availability='VISIBLE_SCOPE_ONLY')
    passage['admission'] = gates.totals()
    values = {}
    for measure in reading.values():
        name = (measure[0] if isinstance(measure, tuple) else measure).source
        values[name] = values.get(name,0) + 1
    passage['observation_sources'] = values
    return passage


def payload(key, demand, phases, live, gates, retrieved, measures, decision, settings):
    items, view = present(decision, demand, settings)
    view['machine_audit'] = document_details(items, demand, settings)
    result = decision.summary()
    if settings['confidential'] and len(items) == 0:
        result.update(reason='INSUFFICIENT_EVIDENCE', omitted={})
    summary = phase_statistics(gates, retrieved, measures, settings)
    return Slip(key, demand, result, live, summary).materialize(phases, items, view)


def outcome_marker(ticket):
    values = (ticket['station_queue'], ticket.get('answer'), ticket['live_binding'], ticket['query'], ticket['decision'])
    framed = canonical(values).encode()
    return sha256(b'\x01' + framed).hexdigest()


def persist(ledger, identifier, raw, actor, active, body, receipt_at):
    check = outcome_marker(body)
    # 原样固化签发时的请求，供后续续用复算在新查询时刻重放；回执一经写入不再改写。
    body['trace'] = dict(form='station_queue', issued_at=receipt_at, result_digest=check,
                         request=canonical(raw))
    ledger.put_receipt(identifier, owner_hash(actor), fingerprint(raw), active.digest(), body, receipt_at)
    return body


def readback(ledger, name, reader, active):
    document = Validated(reader, active).receipt(ledger, name)
    content = json.loads(document['body'])
    stamped = content.get('trace') or {}
    if stamped.get('result_digest') != outcome_marker(content):
        raise Fault('RECEIPT_MISMATCH', '这张回执的裁决摘要与已存数据不符', 409)
    return content





def present(decision, demand, settings):
    alternatives = [record.summary() for record in decision.offers]
    signal = {line['detail']['feature']['source'] for line in alternatives}
    return alternatives, {'queue_advice': {'sources': sorted(signal), 'safe_minimum_minutes': demand.facets.get('minutes', 28)}}


def document_details(result, request, config):
    strata = []
    for record in result:
        details = record['detail'] if 'detail' in record else record
        measure = details.get('machine_minutes')
        signature = details.get('walking_metres')
        capability = details.get('for_loads')
        strata.append({'machine_minutes': measure, 'walking_metres': signature, 'for_loads': capability})
    body = dict(filter_loads=request.facets.get('loads'), business_clock=request.at, trail=strata)
    body['digest'] = fingerprint(body)
    return body
