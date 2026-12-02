import json
from pathlib import Path
from unittest import TestCase

from repairpaper.schema import PaperInquiry, FiberStock, RestorationReview
from repairpaper.sheet_stock import service
from repairpaper.sheet_stock import retrieval as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'repair_sheet_supply.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['sheet_stock']
BASE_FACTS = ('original_fiber', 'grain_requested', 'required_gsm', 'intake_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **material_specs):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | material_specs}
    return RestorationReview(PaperInquiry.parse(request))


def incoming_unverified(at=CLOCK):
    facts = {name: value for name, value in DATA['demand']['facts'].items()
             if name in BASE_FACTS and name != 'original_fiber'}
    return RestorationReview(PaperInquiry.parse(DATA['demand'] | {'at': at, 'facts': facts}))


LIBRARY_SHEET = {'ref': 'library-sheet', 'label': '库内楮纤维补纸', 'group': 'north',
                 'field': '楮纤维修复纸', 'keywords': ['楮纤维修复纸'], 'location_code': 'focus-a',
                 'starts': 100, 'ends': 150, 'pulp_code': 'kozo-old', 'grain': ['long'], 'stock_sheets': 5}
GENERAL_SHEET = {'ref': 'general-sheet', 'label': '通用长纤补纸', 'group': 'south',
                 'field': 'longfiber', 'keywords': ['longfiber'], 'location_code': 'focus-b',
                 'starts': 100, 'pulp_code': 'kozo-b', 'grain': ['long'], 'stock_sheets': 9}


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


    def test_visibility_clock(self):
        # TRAP-42: a future record cannot influence the current decision.
        frame = incoming()
        frame.fiber_terms = tuple(ROWS[0]['keywords'])
        frame.internal['grants'] = {entry.get('access_class') for entry in ROWS}
        frame.supplier_trace['rewritten'] = frame.demand.query
        service.evaluate(frame, ROWS)
        self.assertIn(ROWS[0]['ref'], frame.eligible_sheets)
        self.assertNotIn(ROWS[-1]['ref'], frame.eligible_sheets)
        frame.withdrawn.add(ROWS[0]['ref'])
        frame.eligible_sheets.clear()
        service.evaluate(frame, ROWS)
        self.assertNotIn(ROWS[0]['ref'], frame.eligible_sheets)

    def test_reciprocal_ranking(self):
        # TRAP-50: a higher raw-score scale does not alter rank fusion; ignore repeated keys.
        merged = engine.reciprocal(((2, ('b','a','a')), (1, ('a','b','c'))))
        bias = engine.RRF_OFFSET if hasattr(engine, 'RRF_OFFSET') else engine.rank_offset()
        self.assertAlmostEqual(merged['b'], 2 / (bias + 1) + 1 / (bias + 2))
        self.assertAlmostEqual(merged['a'], 2 / (bias + 2) + 1 / (bias + 1))
        self.assertLess(merged['c'], merged['a'])

    def test_index_emits_only_distinct_token_keys(self):
        pairs = list(service.index_rows(ROWS))
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertGreater(len(pairs), len(ROWS))

    def test_general_reading_recalled_when_library_out_of_stock(self):
        # TRAP-61: 本库缺货时，通用释义作为独立召回通道补回在库替代纸。
        frame = incoming(at=200)
        frame.fiber_terms = ('楮纤维修复纸',)
        frame.internal['fallback_terms'] = ('longfiber',)
        service.evaluate(frame, [LIBRARY_SHEET, GENERAL_SHEET])
        self.assertNotIn('library-sheet', frame.eligible_sheets)
        self.assertIn('general-sheet', frame.eligible_sheets)
        entry = frame.eligible_sheets['general-sheet']
        self.assertIn('glossary_fallback', entry.material_specs['recall'])
        self.assertEqual(frame.supplier_trace['recall']['glossary_fallback'], 1)

    def test_fallback_not_mixed_when_library_has_stock(self):
        # 库内释义有在库结果时，通用释义不参与召回，排序不受干扰。
        frame = incoming(at=120)
        frame.fiber_terms = ('楮纤维修复纸',)
        frame.internal['fallback_terms'] = ('longfiber',)
        service.evaluate(frame, [LIBRARY_SHEET, GENERAL_SHEET])
        self.assertIn('library-sheet', frame.eligible_sheets)
        self.assertNotIn('general-sheet', frame.eligible_sheets)
        self.assertNotIn('fallback_recall', frame.internal)

    def test_disputed_fiber_held_until_original_verified(self):
        # TRAP-62: 两种释义指向不同纤维且原书用料未核实，争议纸暂不签发。
        frame = incoming_unverified(at=200)
        frame.fiber_terms = ('楮纤维修复纸',)
        frame.internal['fallback_terms'] = ('longfiber',)
        service.evaluate(frame, [LIBRARY_SHEET, GENERAL_SHEET])
        self.assertNotIn('general-sheet', frame.eligible_sheets)
        self.assertEqual(frame.rejected_sheets['fiber_dispute_hold'], 1)

    def test_same_fiber_reading_is_not_disputed(self):
        # 两种释义指向同一纤维时不构成争议，通用释义召回的在库纸照常进入订料流程。
        frame = incoming_unverified(at=200)
        frame.fiber_terms = ('楮纤维修复纸',)
        frame.internal['fallback_terms'] = ('longfiber',)
        service.evaluate(frame, [LIBRARY_SHEET, dict(GENERAL_SHEET, pulp_code='kozo-old')])
        self.assertIn('general-sheet', frame.eligible_sheets)
        self.assertEqual(frame.rejected_sheets['fiber_dispute_hold'], 0)
