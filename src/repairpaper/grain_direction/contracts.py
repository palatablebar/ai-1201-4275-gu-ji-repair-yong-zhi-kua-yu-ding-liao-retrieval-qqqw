from dataclasses import dataclass

from ..schema import ContractError, active, boolean, choices, instant, integer, key, number, phrase, strings, temporal, text


@dataclass(frozen=True, slots=True)
class GrainLimit:
    ref: str
    lane: str
    weight: float
    starts: int
    ends: int | None
    values: dict

    @classmethod
    def parse(cls, row):
        unknown = row.keys() - {'ref', 'lane', 'weight', 'starts', 'ends'} - FIELDS.keys()
        if unknown:
            raise ContractError('unknown_policy_field', min(unknown))
        values = {field: check(row[field], field) for field, check in FIELDS.items() if field in row}
        for missing in sorted(REQUIRED - values.keys()):
            raise ContractError('missing_policy_field', missing)
        begin, end = temporal(row)
        return cls(key(row.get('ref'), 'ref'), key(row.get('lane', 'global'), 'lane'),
                   number(row.get('weight', 1), 'weight', -10, 10), begin, end, values)

    def dump(self):
        return dict(ref=self.ref, lane=self.lane, weight=self.weight, starts=self.starts, ends=self.ends, **self.values)


def applicable(frame, rows):
    lanes = {'global', frame.demand.scope}
    order_lines = [row for row in rows if active(row, frame.demand.at) and row.lane in lanes]
    return sorted(order_lines, key=lambda row: (row.lane != frame.demand.scope, -row.starts, row.ref))


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

FIELDS = {
    'offers': string_tags,
    'requires': string_tags,
    'unknown': boolean,
}

REQUIRED = frozenset(('offers', 'requires', 'unknown'))

def verify(row, existing):
    values = row.values
    if not values['offers'] or not values['requires']:
        raise ContractError('empty_compatibility_contract', 'at least one offered and requested class is required')
    for ref, previous_order in existing.items():
        if ref == row.ref or previous_order['lane'] != row.lane:
            continue
        past_end = previous_order.get('ends')
        if (past_end is None or row.starts < past_end) and (row.ends is None or previous_order['starts'] < row.ends):
            raise ContractError('overlapping_policy', ref)
