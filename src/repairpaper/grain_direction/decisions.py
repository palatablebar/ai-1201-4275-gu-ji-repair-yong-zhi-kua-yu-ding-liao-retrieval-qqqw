from ..schema import phrase, strings, text
from ..schema import number
from .contracts import applicable


def evaluate_eligibility(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    order_lines = settings[0]
    for reference, entry in list(frame.eligible_sheets.items()):
        offered = set(order_lines.values['offers'])
        defaults = order_lines.values['requires']
        requested = frame.demand.material_specs.get('grain_requested', defaults)
        if isinstance(requested, str):
            requested = (requested,)
        needed = set(strings(requested, 'grain_requested', lambda value, name: phrase(text(value, name))))
        supported = set(entry.material_specs.get('grain', ())) & offered
        absent = sorted(needed - supported)
        if absent:
            if supported or not order_lines.values['unknown']:
                frame.reject(reference, 'grain_mismatch')
                continue
            frame.rejected_sheets['unverified_capability'] += 1
        points = len(needed & supported) / max(1, len(needed))
        frame.eligible_sheets[reference] = entry.vote('grain_match', points * order_lines.weight,
                                              eligibility=sorted(needed & supported))




def check_grain_angle(record, target):
    measured = record.material_specs.get('grain_angle')
    if measured is None:
        return None
    target = number(target, 'desired_grain_angle', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 10.0:
        return None
    ratio = 1 - gap / 10.0
    return 0.37 * ratio, {'units': 'deg', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_long_fiber(record, minimum):
    measured = record.material_specs.get('long_fiber')
    if measured is None:
        return None
    minimum = number(minimum, 'min_long_fiber', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (24.0 + clearance)
    return 0.32 * ratio, {'units': 'percent', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_sheet_fold(record, maximum):
    measured = record.material_specs.get('sheet_fold')
    if measured is None:
        return None
    maximum = number(maximum, 'max_sheet_fold', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (3.0 + clearance)
    return 0.31 * ratio, {'units': 'deg', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_edge_distortion(record, maximum):
    measured = record.material_specs.get('edge_distortion')
    if measured is None:
        return None
    maximum = number(maximum, 'max_edge_distortion', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (3.0 + clearance)
    return 0.27 * ratio, {'units': 'mm', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('desired_grain_angle', check_grain_angle, 'grain_angle'),
        ('min_long_fiber', check_long_fiber, 'long_fiber'),
        ('max_sheet_fold', check_sheet_fold, 'sheet_fold'),
        ('max_edge_distortion', check_edge_distortion, 'edge_distortion'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'grain_direction'}
            credibility.append(weight)
        else:
            frame.eligible_sheets[ref] = entry.vote('grain_direction_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_eligibility(frame, policies)
