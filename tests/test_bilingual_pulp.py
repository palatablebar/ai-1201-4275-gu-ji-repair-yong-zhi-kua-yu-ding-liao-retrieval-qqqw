import json
from pathlib import Path
from unittest import TestCase

from repairpaper.schema import PaperInquiry, FiberStock, RestorationReview
from repairpaper.bilingual_pulp import service
from repairpaper.bilingual_pulp import rewrite as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'repair_sheet_supply.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['bilingual_pulp']
BASE_FACTS = ('original_fiber', 'grain_requested', 'required_gsm', 'intake_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **material_specs):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | material_specs}
    return RestorationReview(PaperInquiry.parse(request))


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


    def test_scoped_dictionary_beats_global(self):
        preferred = ROWS[0]
        lower = dict(preferred, ref='common-rule', scope='global', expansions=['irrelevant'])
        draft = incoming()
        service.evaluate(draft, [lower, *ROWS])
        self.assertIn(preferred['ref'], draft.supplier_trace['glossary_rules'])
        self.assertNotIn('irrelevant', draft.fiber_terms)

    def test_replacement_drops_previous_expansion(self):
        # TRAP-54: a replaced glossary must not leak its old terms into the next index scan.
        first = incoming()
        service.evaluate(first, ROWS)
        patch = dict(ROWS[0], expansions=['fresh-profile-term'])
        after, rejected = service.apply_patch(ROWS, [patch], 2)
        current = incoming()
        service.evaluate(current, after)
        self.assertEqual(rejected, [])
        self.assertIn('fresh', current.fiber_terms)
        self.assertNotIn('fresh', first.fiber_terms)

    def test_alias_cycle_does_not_duplicate_tokens(self):
        one = ROWS[0]
        two = dict(one, ref='ring-closing', form=one['expansions'][0], expansions=[one['form']])
        result = incoming()
        service.evaluate(result, [one, two])
        self.assertEqual(result.rejected_sheets['alias_cycle_stopped'], 1)
        self.assertEqual(len(result.fiber_terms), len(set(result.fiber_terms)))

    def test_general_reading_kept_as_separate_fallback(self):
        # TRAP-61: 库内释义优先；通用释义留作独立召回通道，不混入主词表。
        scoped = {'ref': 'desk-kozo', 'form': 'kozo', 'expansions': ['deskfiber'], 'scope': 'desk',
                  'priority': 4, 'starts': 100}
        general = {'ref': 'general-kozo', 'form': 'kozo', 'expansions': ['generalfiber'], 'scope': 'global',
                   'starts': 100}
        frame = incoming()
        service.evaluate(frame, [scoped, general])
        self.assertIn('deskfiber', frame.fiber_terms)
        self.assertNotIn('generalfiber', frame.fiber_terms)
        self.assertIn('generalfiber', frame.internal['fallback_terms'])
        self.assertEqual(frame.supplier_trace['fallback_glossary_rules'], ['general-kozo'])

    def test_global_scope_reads_general_glossary_directly(self):
        scoped = {'ref': 'desk-kozo', 'form': 'kozo', 'expansions': ['deskfiber'], 'scope': 'desk',
                  'priority': 4, 'starts': 100}
        general = {'ref': 'general-kozo', 'form': 'kozo', 'expansions': ['generalfiber'], 'scope': 'global',
                   'starts': 100}
        frame = RestorationReview(PaperInquiry.parse(DATA['demand'] | {'scope': 'global'}))
        service.evaluate(frame, [scoped, general])
        self.assertIn('generalfiber', frame.fiber_terms)
        self.assertNotIn('fallback_terms', frame.internal)

    def test_matching_readings_set_no_fallback(self):
        scoped = {'ref': 'desk-kozo', 'form': 'kozo', 'expansions': ['sharedfiber'], 'scope': 'desk',
                  'priority': 4, 'starts': 100}
        general = {'ref': 'general-kozo', 'form': 'kozo', 'expansions': ['sharedfiber'], 'scope': 'global',
                   'starts': 100}
        frame = incoming()
        service.evaluate(frame, [scoped, general])
        self.assertIn('sharedfiber', frame.fiber_terms)
        self.assertNotIn('fallback_terms', frame.internal)
