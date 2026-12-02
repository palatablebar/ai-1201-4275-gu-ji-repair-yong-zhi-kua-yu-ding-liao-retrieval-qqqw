from dataclasses import dataclass

from ..schema import ContractError, active, boolean, choices, instant, integer, key, number, phrase, strings, temporal, text


@dataclass(frozen=True, slots=True)
class SheetEnvelope:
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




FIELDS = {
    'low': lambda value, name: number(value, name, 0, 1_000_000),
    'high': lambda value, name: number(value, name, 0, 1_000_000),
    'margin': lambda value, name: number(value, name, 0, 1),
}

REQUIRED = frozenset(('low', 'high', 'margin'))

def verify(row, existing):
    values = row.values
    if values['low'] > values['high']:
        raise ContractError('inverted_capacity', 'lower bound exceeds operating limit')
    for ref, previous_order in existing.items():
        if ref == row.ref or previous_order['lane'] != row.lane:
            continue
        past_end = previous_order.get('ends')
        if (past_end is None or row.starts < past_end) and (row.ends is None or previous_order['starts'] < row.ends):
            raise ContractError('overlapping_policy', ref)
