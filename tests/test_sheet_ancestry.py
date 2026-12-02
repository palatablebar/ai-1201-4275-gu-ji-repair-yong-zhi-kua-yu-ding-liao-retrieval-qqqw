import json
from pathlib import Path
from unittest import TestCase

from repairpaper.schema import PaperInquiry, FiberStock, RestorationReview
from repairpaper.sheet_ancestry import service
from repairpaper.sheet_ancestry import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'repair_sheet_supply.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['sheet_ancestry']
BASE_FACTS = ('original_fiber', 'grain_requested', 'required_gsm', 'intake_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **material_specs):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | material_specs}
    return RestorationReview(PaperInquiry.parse(request))



def ready(values, **request):
    frame = incoming(**request)
    frame.eligible_sheets['option'] = FiberStock('option','candidate','north',values)
    return frame


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_blocks_future_edition(self):
        field = ROWS[0]['field']
        future = ready({'paper_family': 'series', field: CLOCK+1})
        service.evaluate(future, ROWS)
        self.assertEqual(future.rejected_sheets['retired_paper'], 1)

    def test_selects_newest_for_family(self):
        field = ROWS[0]['field']
        trial = ready({'paper_family': 'series', field: CLOCK-1})
        for ref in ('old', 'earlier'):
            trial.eligible_sheets[ref] = FiberStock(ref, 'old', 'north', {'paper_family':'series', field:CLOCK-30})
        service.evaluate(trial, ROWS)
        self.assertEqual(trial.eligible_sheets['option'].material_specs['edition_stamp'], CLOCK-1)
        self.assertEqual(len(trial.eligible_sheets), ROWS[0]['tenure'])

    def test_plain_query_cannot_read_ahead(self):
        field = ROWS[0]['field']
        too_soon = ready({'paper_family':'series', field:CLOCK+2}, **{'intake_at': CLOCK+300})
        service.evaluate(too_soon, ROWS)
        self.assertNotIn('option', too_soon.eligible_sheets)
