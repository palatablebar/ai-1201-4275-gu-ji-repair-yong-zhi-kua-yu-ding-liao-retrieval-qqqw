from collections import defaultdict

from ..schema import instant
from ..schema import number
from .contracts import applicable


def evaluate_editions(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    rule = settings[0]
    requested_at = instant(frame.demand.material_specs.get('intake_at', frame.demand.at), 'intake_at')
    reference_time = min(requested_at, frame.demand.at, rule.values['ceiling'])
    group_versions = defaultdict(list)
    for ref, entry in list(frame.eligible_sheets.items()):
        issue = entry.material_specs.get(rule.values['field'])
        family = entry.material_specs.get('paper_family', '')
        if not family or type(issue) is not int or issue > reference_time:
            frame.reject(ref, 'retired_paper')
        else:
            group_versions[family].append((issue, ref))
    for revisions in group_versions.values():
        latest = max(issue for issue, _ in revisions)
        for index, (issue, ref) in enumerate(sorted(revisions, key=lambda item: (-item[0], item[1]))):
            if index >= rule.values['tenure']:
                frame.reject(ref, 'retired_paper')
                continue
            penalty = (latest - issue) / max(1, reference_time - issue)
            frame.eligible_sheets[ref] = frame.eligible_sheets[ref].vote('paper_generation', rule.weight * (1 - penalty),
                                                           edition_stamp=issue)




def check_supplier_age(record, maximum):
    measured = record.material_specs.get('supplier_age')
    if measured is None:
        return None
    maximum = number(maximum, 'max_source_age', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (9.0 + clearance)
    return 0.28 * ratio, {'units': 'months', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_lot_variance(record, maximum):
    measured = record.material_specs.get('lot_variance')
    if measured is None:
        return None
    maximum = number(maximum, 'max_lot_variance', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (4.0 + clearance)
    return 0.37 * ratio, {'units': 'percent', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_run_yield(record, minimum):
    measured = record.material_specs.get('run_yield')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_run_yield', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (13.0 + clearance)
    return 0.34 * ratio, {'units': '张', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_drying_span(record, target):
    measured = record.material_specs.get('drying_span')
    if measured is None:
        return None
    target = number(target, 'drying_target', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 8.0:
        return None
    ratio = 1 - gap / 8.0
    return 0.3 * ratio, {'units': 'h', 'observed': measured,
                               'request': target, 'constraint': 'near'}


def operational_constraints(frame):
    checks = (
        ('max_source_age', check_supplier_age, 'supplier_age'),
        ('max_lot_variance', check_lot_variance, 'lot_variance'),
        ('minimum_run_yield', check_run_yield, 'run_yield'),
        ('drying_target', check_drying_span, 'drying_span'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'sheet_ancestry'}
            credibility.append(weight)
        else:
            frame.eligible_sheets[ref] = entry.vote('sheet_ancestry_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_editions(frame, policies)
