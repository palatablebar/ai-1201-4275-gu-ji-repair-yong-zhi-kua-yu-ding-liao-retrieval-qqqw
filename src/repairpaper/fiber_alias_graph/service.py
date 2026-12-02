from collections import Counter
import json

from ..schema import ContractError, encode, key
from .contracts import PulpConnection, verify
from .transitions import assess

STAGE = 'fiber_alias_graph'


def apply_patch(previous, changes, revision):
    stored = {row['ref']: row for row in previous}
    failed = []
    refs = Counter(row.get('ref') for row in changes if isinstance(row, dict) and isinstance(row.get('ref'), str))
    for position, change in enumerate(changes, 1):
        try:
            if not isinstance(change, dict):
                raise ContractError('invalid_row', 'expected an object')
            reference = key(change.get('ref'), 'ref')
            if refs[reference] > 1:
                raise ContractError('duplicate_patch_key', reference)
            if change.get('delete') is True:
                if change.keys() != {'ref', 'delete'}:
                    raise ContractError('ambiguous_tombstone', reference)
                if reference not in stored:
                    raise ContractError('missing_tombstone', reference)
                del stored[reference]
                continue
            record = PulpConnection.parse(change)
            verify(record, stored)
            stored[reference] = json.loads(encode(record.dump()))
        except ContractError as rejected:
            failed.append({'row': position, 'code': rejected.code, 'detail': str(rejected)})
    return [stored[ref] for ref in sorted(stored)], failed


def evaluate(frame, source):
    decoded = [PulpConnection.parse(row) for row in source]
    assess(frame, decoded)



from .transitions import shortest
from .contracts import applicable


def prepare(frame, candidates):
    edges = applicable(frame, [PulpConnection.parse(raw) for raw in candidates])
    if edges:
        start = key(frame.demand.material_specs.get('original_fiber', edges[0].values['origin']))
        scope = min(edge.values['cap'] for edge in edges)
        frame.internal['route_distance'] = shortest(start, edges, scope)
