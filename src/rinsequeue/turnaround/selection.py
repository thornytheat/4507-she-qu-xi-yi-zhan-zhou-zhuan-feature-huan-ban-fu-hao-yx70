from collections import Counter

from .contracts import Decision, Offer


def allocate(prospects, demand, measures, settings, reader):
    queue, absent = [], Counter()
    minimum = demand.facets.get('minutes', 28) * demand.facets.get('loads', 1)
    for station in prospects:
        item = station.card['attrs']
        measured = measures[station.key]
        if measured.value < minimum:
            absent['MACHINE_MINUTES_SHORT'] += 1
            continue
        cycle = demand.facets.get('minutes', 28)
        calculate = service_schedule(demand.facets.get('loads', 1), measured.value, cycle, demand.facets.get('max_wait', 40))
        if calculate is None:
            absent['NO_COMPLETE_CYCLE'] += 1
            continue
        reliability = trust_strength(measured.source, settings['reading_trust'])
        headroom = min((measured.value - minimum) / max(minimum, 1), 2)
        score = reliability + headroom / 4 + station.strength - item['walk_metres'] / 2800
        queue.append(Offer(station, score, 'MEASURED_QUEUE' if measured.source != 'catalog' else 'MANUAL_RESERVE',
                           {'machine_minutes': measured.value, 'walking_metres': item['walk_metres'],
                            'for_loads': demand.facets.get('loads', 1), 'feature': measured.summary(), 'cycle_schedule': calculate}))
    queue.sort(key=lambda slot: (-slot.value, slot.detail['walking_metres'], slot.candidate.key))
    return queue, absent, 'LAUNDRY_CHOICES' if queue else 'NO_OPEN_DRUMS'


def service_schedule(loads, machine_minutes, cycle, maximum_wait):
    """Conservative schedule across machines known to have a full cycle free."""
    if cycle < 1 or loads < 1 or machine_minutes < 0:
        return None
    machines = machine_minutes // cycle
    if not machines:
        return None
    slots = min(machines, loads)
    finish = []
    for load in range(loads):
        starts = (load // slots) * cycle
        if starts > maximum_wait:
            return None
        finish.append({'load': load + 1, 'estimated_start_min': starts, 'finish_min': starts + cycle})
    return finish


def trust_strength(source, configured):
    if source in configured:
        return configured[source]
    return configured['unknown']


def batch_check(machines, offer):
    timetable = offer.detail['cycle_schedule']
    billed = sum(part['finish_min'] - part['estimated_start_min'] for part in timetable)
    quota = {'estimated_cycle_load_minutes': billed, 'largest_drum_kg': machines['largest_drum_kg'],
             'payment_modes': machines['operator_payment'], 'equipment_profile': machines['shift_power']}
    if billed > offer.detail['machine_minutes']:
        return 'CYCLE_CONTRACT_OVERFLOW', quota
    return None, quota


def contract_check(options):
    for station in options:
        schedule = station.detail['cycle_schedule']
        if len(schedule) != station.detail['for_loads']:
            return 'MISSING_CYCLE_SLOT'
        if len({round['load'] for round in schedule}) != len(schedule):
            return 'LOAD_SLOT_ALREADY_USED'
        if any(round['finish_min'] <= round['estimated_start_min'] for round in schedule):
            return 'EMPTY_CYCLE_SLOT'
    return None
