from dataclasses import dataclass

from ..schema import ContractError, active, boolean, choices, instant, integer, key, number, phrase, strings, temporal, text


@dataclass(frozen=True, slots=True)
class PulpConnection:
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
    'origin': key,
    'target': key,
    'cost': lambda value, name: integer(value, name, 1, 86_400),
    'cap': lambda value, name: integer(value, name, 1, 86_400),
}

REQUIRED = frozenset(('origin', 'target', 'cost', 'cap'))

def verify(row, existing):
    values = row.values
    if values['origin'] == values['target']:
        raise ContractError('self_transfer', 'an edge must connect different nodes')
    for ref, previous_order in existing.items():
        overlap = (previous_order.get('ends') is None or row.starts < previous_order['ends']) and (row.ends is None or previous_order.get('starts', 0) < row.ends)
        same_scope = previous_order.get('lane', 'global') == row.lane and previous_order.get('origin') == values['origin'] and previous_order.get('target') == values['target']
        if ref != row.ref and overlap and same_scope:
            raise ContractError('overlapping_policy', ref)
