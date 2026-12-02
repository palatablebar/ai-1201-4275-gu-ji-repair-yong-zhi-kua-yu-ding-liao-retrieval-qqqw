from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from repairpaper.cli import SAMPLES, trace_case
from repairpaper.desk import PaperDesk
from repairpaper.schema import ContractError


class TestReleaseLifecycle(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.filename = Path(root.name) / 'counter.sqlite'
        self.engine = PaperDesk(self.filename)
        self.sample = json.loads(SAMPLES.read_text(encoding='utf-8'))

    def test_store_is_wal(self):
        with self.engine.journal.transaction() as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_stale_revision_does_not_publish(self):
        # TRAP-26: the second publisher observes a changed base and must reload.
        self.engine.publish(self.sample['seed'])
        losing = dict(self.sample['seed'], command='old-base')
        with self.assertRaises(ContractError) as seen:
            self.engine.publish(losing)
        self.assertEqual(seen.exception.code, 'revision_conflict')
        self.assertEqual(self.engine.status()['revision'], 1)

    def test_same_command_can_be_replayed_after_restart(self):
        first = self.engine.publish(self.sample['seed'])
        reopened = PaperDesk(self.filename)
        replay = reopened.publish(self.sample['seed'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['profiles'], first['profiles'])
        changed = dict(self.sample['seed'], reason='changed description')
        with self.assertRaises(ContractError) as seen:
            reopened.publish(changed)
        self.assertEqual(seen.exception.code, 'command_conflict')

    def test_request_does_not_inherit_previous_candidates(self):
        # TRAP-53: a different query evaluated next must not share a prior candidate frame.
        self.engine.publish(self.sample['seed'])
        original = self.sample['demand']
        first = self.engine.lookup(original)
        changed = original | {'query':'unrecognized phrase for this desk', 'scope':'unknown-desk', 'thread':None}
        self.engine.lookup(changed)
        again = self.engine.lookup(original)
        self.assertTrue(first['result'])
        self.assertEqual(first['result'], again['result'])
        self.assertEqual(first['profiles'], again['profiles'])

    def test_release_is_atomic_for_concurrent_publishers(self):
        self.engine.publish(self.sample['seed'])
        later = self.sample['change']
        def publish(item):
            try:
                return PaperDesk(self.filename).publish(item)['revision']
            except ContractError as error:
                return error.code
        revisions = [dict(later, command=f'publisher-{n}') for n in (0, 1)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            observed = list(pool.map(publish, revisions))
        self.assertCountEqual(observed, [2, 'revision_conflict'])
        self.assertEqual(self.engine.lookup(self.sample['degraded'])['revision'], 2)

    def test_whole_release_carries_versions_to_receipt(self):
        record = trace_case(self.engine, self.sample)
        self.assertEqual([record[part]['revision'] for part in ('normal','degraded','recheck')], [1,2,3])
        self.assertTrue(record['normal']['result'])
        changed = record['change']['profiles']
        explained = {key: row['version'] for key, row in record['degraded']['profiles'].items()}
        self.assertEqual(changed, explained)
        self.assertGreaterEqual(sum(revision == 2 for revision in changed.values()), 3)
        rows = record['change']['rejected']['sheet_stock']
        self.assertEqual([row['code'] for row in rows], ['invalid_window','unmapped_supplier_unit'])
        self.assertEqual(record['restore']['restored_from'], 1)
        self.assertEqual(record['recheck']['profiles']['sheet_stock']['version'], 1)
        withdrawn = self.sample['change']['withdrawals']
        self.assertTrue(set(withdrawn).isdisjoint(item['ref'] for item in record['recheck']['result']))

    def test_cli_demo_uses_same_service_and_leaves_database_untouched(self):
        source = Path(__file__).resolve().parents[1] / 'src'
        result = subprocess.run([sys.executable, '-m', 'repairpaper', '--db', str(self.filename), 'demo'],
                                cwd=source, check=True, capture_output=True, text=True, timeout=8)
        snapshot = json.loads(result.stdout)
        self.assertEqual(snapshot['degraded']['revision'], 2)
        self.assertEqual(self.engine.status()['revision'], 0)

    def test_incremental_postings_match_full_scan_for_active_profile(self):
        first = self.engine.publish(self.sample['seed'])
        changed = self.engine.publish(self.sample['change'])
        from repairpaper.sheet_stock.service import index_rows
        with self.engine.journal.transaction() as db:
            active = self.engine.journal.read_profiles(db, changed['revision'])['sheet_stock']
            actual = {(row[0],row[1]) for row in db.execute(
                      'SELECT ref, token FROM postings WHERE stage=? AND profile=?', ('sheet_stock', active[0]))}
            self.assertSetEqual(actual, set(index_rows(active[2])))
            self.assertGreater(db.execute('SELECT count(*) FROM postings WHERE stage=? AND profile=?',
                                          ('sheet_stock', first['revision'])).fetchone()[0], 0)


class TestGlossaryFallbackLifecycle(TestCase):
    SEED = {
        'command': 'fallback-seed',
        'expected': 0,
        'reason': '导入通用释义回退场景',
        'operations': {
            'bilingual_pulp': [
                {'ref': 'desk-reading', 'form': 'kozo', 'expansions': ['楮纤维修复纸'], 'scope': 'desk',
                 'priority': 4, 'starts': 100},
                {'ref': 'general-reading', 'form': 'kozo', 'expansions': ['longfiber'], 'scope': 'global',
                 'starts': 100},
            ],
            'sheet_stock': [
                {'ref': 'library-sheet', 'label': '库内楮纤维补纸', 'group': 'north',
                 'field': '楮纤维修复纸', 'keywords': ['楮纤维修复纸'], 'location_code': 'focus-a',
                 'starts': 100, 'ends': 150, 'quality': 0.9,
                 'pulp_code': 'kozo-old', 'paper_gsm': 40, 'grain': ['long'],
                 'paper_family': 'first-family', 'sheet_at': 120, 'stock_sheets': 5},
                {'ref': 'general-sheet', 'label': '通用长纤补纸', 'group': 'south',
                 'field': 'longfiber', 'keywords': ['longfiber'], 'location_code': 'focus-b',
                 'starts': 100, 'quality': 0.9,
                 'pulp_code': 'kozo-b', 'paper_gsm': 40,
                 'paper_family': 'second-family', 'sheet_at': 120, 'stock_sheets': 9},
            ],
            'fiber_alias_graph': [
                {'ref': 'substitution', 'starts': 100, 'origin': 'kozo-old', 'target': 'kozo-b',
                 'cost': 1, 'cap': 5},
            ],
            'paper_tolerances': [
                {'ref': 'envelope', 'starts': 100, 'weight': 0.5, 'low': 6, 'high': 48, 'margin': 0.15},
            ],
            'grain_direction': [
                {'ref': 'grain', 'starts': 100, 'weight': 0.5, 'offers': ['long'], 'requires': ['long'],
                 'unknown': True},
            ],
            'sheet_ancestry': [
                {'ref': 'ancestry', 'starts': 100, 'weight': 0.5, 'field': 'sheet_at', 'ceiling': 10000,
                 'tenure': 2},
            ],
            'conservation_order': [
                {'ref': 'delivery', 'group_cap': 2, 'min_score': 0, 'starts': 100},
            ],
        },
    }
    QUERY = {'query': 'kozo', 'at': 200, 'actor': 'operator', 'scope': 'desk', 'limit': 5,
             'facts': {'original_fiber': 'kozo-old', 'grain_requested': 'long', 'required_gsm': 20,
                       'intake_at': 200}}

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.engine = PaperDesk(Path(root.name) / 'counter.sqlite')
        self.engine.publish(self.SEED)

    def query(self, **updates):
        request = self.QUERY | updates
        if 'facts' not in updates:
            request['facts'] = dict(self.QUERY['facts'])
        return self.engine.lookup(request)

    def test_general_reading_signs_held_and_retired(self):
        # 本库缺货：通用释义召回的在库纸有替代依据且符合订料条件，可以签单。
        verified = self.query(at=200, facts=dict(self.QUERY['facts'], intake_at=200))
        self.assertEqual([row['ref'] for row in verified['result']], ['general-sheet'])
        self.assertIn('glossary_fallback', verified['result'][0]['recall'])
        self.assertEqual(verified['result'][0]['transfer_path'], ['substitution'])
        self.assertEqual(verified['context']['recall']['glossary_fallback'], 1)
        self.assertEqual(verified['context']['conservation_order_receipt']['count'], 1)

        # 原书用料未核实：两种释义指向不同纤维，争议纸暂不签发。
        facts = {name: value for name, value in self.QUERY['facts'].items() if name != 'original_fiber'}
        unverified = self.query(at=200, facts=facts)
        self.assertEqual(unverified['result'], [])
        self.assertEqual(unverified['reasons'].get('fiber_dispute_hold'), 1)
        self.assertTrue(unverified['context']['decision'].endswith('_no_action'))

        # 本库有货：通用释义不混入召回与排序，只有库内释义指向的在库纸出单。
        stocked = self.query(at=120, facts=dict(self.QUERY['facts'], intake_at=120))
        self.assertEqual([row['ref'] for row in stocked['result']], ['library-sheet'])
        self.assertNotIn('glossary_fallback', stocked['context']['recall'])
        for line in stocked['result']:
            self.assertNotIn('glossary_fallback', line['recall'])

        # TRAP-63: 词表改版使旧释义失效后，只靠旧释义召回的纸不再出单。
        revision = self.engine.publish({
            'command': 'glossary-revision', 'expected': 1, 'reason': '词表改版，旧释义失效',
            'operations': {'bilingual_pulp': [
                {'ref': 'general-reading', 'form': 'kozo', 'expansions': ['cottonfiber'], 'scope': 'global',
                 'starts': 100},
            ]},
        })
        self.assertEqual(revision['revision'], 2)
        retired = self.query(at=200, facts=dict(self.QUERY['facts'], intake_at=200))
        self.assertEqual(retired['result'], [])
