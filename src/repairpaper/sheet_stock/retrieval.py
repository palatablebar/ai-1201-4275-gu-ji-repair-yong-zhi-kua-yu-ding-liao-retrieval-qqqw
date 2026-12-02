from collections import Counter, defaultdict
from math import log1p
import re

from ..schema import FiberStock, active, instant, number, phrase, terms

class Shelf:
    def __init__(self, listings):
        self.listings = tuple(listings)

    @staticmethod
    def relevance(wanted, record, table):
        order_lines = {term:value for term,value in table.items() if term in wanted}
        if not order_lines:
            return 0., order_lines
        count = len(order_lines)
        left = len(wanted) - count
        right = len(table) - count
        denominator = count + .8 * left + .04 * right
        tversky = count / denominator
        anchors = sum(1 for term in order_lines if term.isascii() and len(term)>2)
        relevance = tversky * (1 + max(order_lines.values())) + min(.5, anchors / 5)
        return relevance * (.9 + record.quality/5), order_lines

    def lexical(self, frame, eligible):
        wanted = set(frame.fiber_terms)
        refs = frame.indexed if frame.indexed is not None else eligible
        for ref in refs:
            record = eligible.get(ref)
            if not record:
                continue
            value, terms_found = self.relevance(wanted,record,record.token_weights())
            if terms_found:
                yield record, value, terms_found


def lexical_candidates(frame, rows):
    shelf = Shelf(rows)
    visible = {}
    for row in shelf.listings:
        if row.ref in frame.withdrawn or not active(row, frame.demand.at):
            continue
        if permitted(frame, row):
            visible[row.ref] = row
    scores = list(shelf.lexical(frame, visible))
    for row, weight, hits in scores:
        material_specs = row.material_specs | {'starts': row.starts, 'ends': row.ends, 'field': row.field,
                             'keywords': row.keywords, 'matched': sorted(hits)}
        frame.eligible_sheets[row.ref] = FiberStock(row.ref, row.label, row.group, material_specs).vote('lexical', weight)
    augment(frame, visible)
    operational_constraints(frame)


def permitted(frame, row):
    return True
RRF_OFFSET = 11
LEXICAL_WEIGHT = 1.3
DOMAIN_WEIGHT = 0.8
DOMAIN_LABEL = 'fiber_alias_graph'

def domain_lane(frame, inventory):
    lineage = frame.internal.get('route_distance', {})
    match = frame.demand.material_specs.get('grain_requested', 'long')
    return ordered((1 / (1 + lineage[row.material_specs['pulp_code']][0]), ref) for ref, row in inventory.items()
                   if row.material_specs.get('pulp_code') in lineage and match in row.material_specs.get('grain', ()))


def ordered(scored):
    above_zero = (pair for pair in scored if pair[0] > 0)
    return tuple(ref for _, ref in sorted(above_zero, key=lambda pair: (-pair[0], pair[1]))[:120])


def reciprocal(lanes):
    sums = defaultdict(float)
    for weight, ranking in lanes:
        for position, ref in enumerate(dict.fromkeys(ranking), 1):
            sums[ref] += weight / (RRF_OFFSET + position)
    return dict(sums)


def augment(frame, visible):
    rank_based = tuple(item.ref for item in frame.ordered())
    policy_based = domain_lane(frame, visible)
    fused = reciprocal(((LEXICAL_WEIGHT, rank_based), (DOMAIN_WEIGHT, policy_based)))
    for ref, normal in fused.items():
        previous = frame.eligible_sheets.get(ref)
        listing = visible[ref]
        if previous is None:
            material_specs = listing.material_specs | {'starts': listing.starts, 'ends': listing.ends, 'field': listing.field,
                                     'keywords': listing.keywords, 'matched': []}
        else:
            material_specs = previous.material_specs
        methods = tuple(method for method, ordering in (('term', rank_based), (DOMAIN_LABEL, policy_based)) if ref in ordering)
        frame.eligible_sheets[ref] = FiberStock(ref, listing.label, listing.group, material_specs | {'recall': methods}).vote('rank_fusion', normal * RRF_OFFSET)
    frame.supplier_trace['recall'] = {'terms': len(rank_based), DOMAIN_LABEL: len(policy_based)}


def check_stock_sheets(record, minimum):
    measured = record.material_specs.get('stock_sheets')
    if measured is None:
        return None
    minimum = number(minimum, 'min_stock_sheets', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (5.0 + clearance)
    return 0.34 * ratio, {'units': '张', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_paper_square(record, target):
    measured = record.material_specs.get('paper_square')
    if measured is None:
        return None
    target = number(target, 'preferred_square', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 24.0:
        return None
    ratio = 1 - gap / 24.0
    return 0.31 * ratio, {'units': 'cm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_paper_delay(record, maximum):
    measured = record.material_specs.get('paper_delay')
    if measured is None:
        return None
    maximum = number(maximum, 'max_paper_delay', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (7.0 + clearance)
    return 0.32 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('min_stock_sheets', check_stock_sheets, 'stock_sheets'),
        ('preferred_square', check_paper_square, 'paper_square'),
        ('max_paper_delay', check_paper_delay, 'paper_delay'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'sheet_stock'}
            credibility.append(weight)
        else:
            frame.eligible_sheets[ref] = entry.vote('sheet_stock_measurements', sum(credibility), criteria=explanations)
