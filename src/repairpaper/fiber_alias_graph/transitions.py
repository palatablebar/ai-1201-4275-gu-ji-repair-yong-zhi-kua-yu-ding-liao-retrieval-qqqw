from collections import defaultdict
from heapq import heappop, heappush

from ..schema import key
from ..schema import number
from .contracts import applicable


def shortest(origin, arcs, maximum):
    connections = defaultdict(list)
    for edge in arcs:
        fields = edge.values
        connections[fields['origin']].append((fields['target'], fields['cost'], edge.ref))
    settled = {}
    pending = [(0, (), origin)]
    while pending:
        distance, hops, position = heappop(pending)
        if position in settled:
            continue
        settled[position] = (distance, hops)
        for neighbor, increment, edge in connections[position]:
            cost = distance + increment
            if neighbor not in settled and cost <= maximum:
                heappush(pending, (cost, (*hops, edge), neighbor))
    return settled


def evaluate_transfers(frame, edges):
    edges = applicable(frame, edges)
    if not edges:
        for ref in tuple(frame.eligible_sheets):
            frame.reject(ref, 'fiber_relation_missing')
        return
    origin = key(frame.demand.material_specs.get('original_fiber', edges[0].values['origin']), 'original_fiber')
    reachable = shortest(origin, edges, min(edge.values['cap'] for edge in edges))
    for reference, option in list(frame.eligible_sheets.items()):
        path = reachable.get(option.material_specs.get('pulp_code'))
        if path is None:
            frame.reject(reference, 'fiber_relation_missing')
            continue
        distance, edges = path
        frame.eligible_sheets[reference] = option.vote('fiber_lineage', 1 / (1 + distance),
                                                transfer_cost=distance, transfer_path=list(edges))




def check_fiber_strength(record, minimum):
    measured = record.material_specs.get('fiber_strength')
    if measured is None:
        return None
    minimum = number(minimum, 'min_fiber_strength', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (9.0 + clearance)
    return 0.39 * ratio, {'units': 'N', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_secondary_pulp(record, maximum):
    measured = record.material_specs.get('secondary_pulp')
    if measured is None:
        return None
    maximum = number(maximum, 'max_secondary_pulp', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (5.0 + clearance)
    return 0.32 * ratio, {'units': 'percent', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_sheet_distance(record, maximum):
    measured = record.material_specs.get('sheet_distance')
    if measured is None:
        return None
    maximum = number(maximum, 'max_source_distance', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (8.0 + clearance)
    return 0.25 * ratio, {'units': 'km', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_patch_reach(record, target):
    measured = record.material_specs.get('patch_reach')
    if measured is None:
        return None
    target = number(target, 'required_patch_reach', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 10.0:
        return None
    ratio = 1 - gap / 10.0
    return 0.26 * ratio, {'units': 'cm', 'observed': measured,
                               'request': target, 'constraint': 'near'}


def operational_constraints(frame):
    checks = (
        ('min_fiber_strength', check_fiber_strength, 'fiber_strength'),
        ('max_secondary_pulp', check_secondary_pulp, 'secondary_pulp'),
        ('max_source_distance', check_sheet_distance, 'sheet_distance'),
        ('required_patch_reach', check_patch_reach, 'patch_reach'),
    )
    filtered = [(field, evaluator, metric, frame.demand.material_specs[field]) for field, evaluator, metric in checks
                if field in frame.demand.material_specs]
    if not filtered:
        return
    for ref, entry in list(frame.eligible_sheets.items()):
        explanations = dict(entry.material_specs.get('criteria', {}))
        credibility = []
        for field, verify, metric, value in filtered:
            admissible = verify(entry, value)
            if admissible is None:
                frame.reject(ref, metric + '_constraint')
                break
            weight, proof = admissible
            explanations[field] = proof | {'field': metric, 'stage': 'fiber_alias_graph'}
            credibility.append(weight)
        else:
            frame.eligible_sheets[ref] = entry.vote('fiber_alias_graph_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_transfers(frame, policies)
