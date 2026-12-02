from ..schema import number
from ..schema import number
from .contracts import applicable


def evaluate_capacity(frame, policies):
    valid = applicable(frame, policies)
    if not valid:
        return
    sizing = valid[0]
    lower, upper = (sizing.values[k] for k in ('low', 'high'))
    desired = number(frame.demand.material_specs.get('required_gsm', lower), 'required_gsm', 0, 1_000_000)
    allowance = desired * (1 + sizing.values['margin'])
    if desired < lower or allowance > upper:
        for reference in tuple(frame.eligible_sheets):
            frame.reject(reference, 'gsm_outside_tolerance')
        return
    width = upper - lower
    for reference, choice in list(frame.eligible_sheets.items()):
        ceiling = choice.material_specs.get('paper_gsm')
        if ceiling is None or min(ceiling, upper) < allowance:
            frame.reject(reference, 'gsm_outside_tolerance')
            continue
        slack = min(ceiling, upper) - allowance
        normalized = slack / width if width else 0.
        frame.eligible_sheets[reference] = choice.vote('gsm_headroom', sizing.weight * normalized,
                                               operating_slack=round(slack, 4))




def check_paper_caliper(record, target):
    measured = record.material_specs.get('paper_caliper')
    if measured is None:
        return None
    target = number(target, 'wanted_caliper', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 3.0:
        return None
    ratio = 1 - gap / 3.0
    return 0.38 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_wet_strength(record, minimum):
    measured = record.material_specs.get('wet_strength')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_wet_strength', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (8.0 + clearance)
    return 0.3 * ratio, {'units': 'N', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_absorb_time(record, target):
    measured = record.material_specs.get('absorb_time')
    if measured is None:
        return None
    target = number(target, 'target_absorb_time', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 6.0:
        return None
    ratio = 1 - gap / 6.0
    return 0.28 * ratio, {'units': 's', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_wood_ash(record, maximum):
    measured = record.material_specs.get('wood_ash')
    if measured is None:
        return None
    maximum = number(maximum, 'max_wood_ash', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (2.0 + clearance)
    return 0.29 * ratio, {'units': 'percent', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('wanted_caliper', check_paper_caliper, 'paper_caliper'),
        ('minimum_wet_strength', check_wet_strength, 'wet_strength'),
        ('target_absorb_time', check_absorb_time, 'absorb_time'),
        ('max_wood_ash', check_wood_ash, 'wood_ash'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'paper_tolerances'}
            credibility.append(weight)
        else:
            frame.eligible_sheets[ref] = entry.vote('paper_tolerances_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_capacity(frame, policies)
