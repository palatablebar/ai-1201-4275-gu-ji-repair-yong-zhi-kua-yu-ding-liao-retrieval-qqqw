from .journal import MaterialRegister
from .schema import ContractError, PaperInquiry, RestorationReview, boolean, checksum, encode, instant, integer, key, text

from .bilingual_pulp import service as bilingual_pulp
from .sheet_stock import service as sheet_stock
from .fiber_alias_graph import service as fiber_alias_graph
from .paper_tolerances import service as paper_tolerances
from .grain_direction import service as grain_direction
from .sheet_ancestry import service as sheet_ancestry
from .conservation_order import service as conservation_order

ORDER = (bilingual_pulp, sheet_stock, fiber_alias_graph, paper_tolerances, grain_direction, sheet_ancestry, conservation_order)
OPERATORS = {module.STAGE: module for module in ORDER}
LEXICON, INVENTORY, *RULES, DELIVERY = ORDER
PROTECTED = ()


def parse_operations(raw):
    commands = raw.get('operations', {})
    if not isinstance(commands, dict) or set(commands) - OPERATORS.keys():
        raise ContractError('unknown_stage', 'operation keys must identify known stages')
    for stage, items in commands.items():
        if not isinstance(items, list) or len(items) > 1000:
            raise ContractError('invalid_patch', stage)
    return commands


def parse_blocks(raw):
    items = raw.get('withdrawals', {})
    if not isinstance(items, dict) or len(items) > 1000:
        raise ContractError('invalid_withdrawals', 'withdrawals must be keyed by reference')
    return {key(ref, 'reference'): boolean(block, ref) for ref, block in items.items()}


def parse_release(raw):
    unexpected = raw.keys() - {'command', 'expected', 'reason', 'operations', 'withdrawals', 'restore'}
    if unexpected:
        raise ContractError('unknown_release_field', min(unexpected))
    identifier = key(raw.get('command'), 'command')
    expected = integer(raw.get('expected'), 'expected', 0, 2**63 - 1)
    restore = raw.get('restore')
    if restore is not None:
        restore = integer(restore, 'restore', 0, 2**63 - 1)
    return identifier, expected, text(raw.get('reason'), 'reason'), restore


class PaperDesk:
    def __init__(self, filename):
        self.journal = MaterialRegister(filename)

    def publish(self, request):
        command_id, expected_head, reason, restore_to = parse_release(request)
        edits, withdrawn = parse_operations(request), parse_blocks(request)
        if restore_to is not None and (edits or withdrawn):
            raise ContractError('mixed_restore', 'restore and editable records require separate releases')
        stamp = checksum(request)
        with self.journal.transaction(change=True) as db:
            earlier = self.journal.load_replay(db, command_id, stamp)
            if earlier:
                return dict(earlier, replayed=True)
            latest = self.journal.head(db)
            if latest != expected_head:
                raise ContractError('revision_conflict', f'{expected_head} != {latest}')
            snapshot = self.journal.read_profiles(db, latest)
            if restore_to is not None:
                target = self.restoration(db, restore_to, snapshot)
            else:
                target = snapshot.copy()
            update = self.apply_edits(db, edits, snapshot, target, latest + 1)
            audited, failures, pointers = update
            proposed = audited or withdrawn or restore_to is not None
            if proposed:
                destination = latest + 1
                self.journal.commit_release(db,destination,latest,restore_to,reason,pointers,withdrawn)
            else:
                destination = latest
            answer = {'parent':latest,'revision':destination,'restored_from':restore_to,'profiles':pointers,
                      'changes':audited,'rejected':failures,'withdrawal_changes':len(withdrawn),'replayed':False}
            db.execute('INSERT INTO commands(command_id,digest,receipt) VALUES (?,?,?)', (command_id,stamp,encode(answer)))
            return answer

    def restoration(self, db, revision, live):
        known = db.execute('SELECT EXISTS(SELECT 1 FROM releases WHERE revision=?)',[revision]).fetchone()[0]
        if not known:
            raise ContractError('unknown_release', str(revision))
        original = self.journal.read_profiles(db,revision)
        for stage in set(live).intersection(PROTECTED):
            original[stage] = live[stage]
        return original

    def apply_edits(self, db, commands, established, target, new_version):
        accepted, rejections = {}, {}
        pointers = {label:value[0] for label,value in target.items()}
        for label, actions in sorted(commands.items()):
            handler = OPERATORS[label]
            profile, proof, original = established.get(label, (0, '', []))
            replacement, rejected = handler.apply_patch(original, actions, new_version)
            if rejected:
                rejections[label] = rejected
            if original == replacement:
                continue
            rows_to_index = INVENTORY.index_rows if handler is INVENTORY else None
            self.journal.build_profile(db,label,new_version,(profile,original),replacement,rows_to_index)
            pointers[label] = new_version
            accepted[label] = dict(before=len(original),after=len(replacement))
        return accepted, rejections, pointers

    def lookup(self, raw, actor=None):
        demand = PaperInquiry.parse(raw, actor)
        with self.journal.transaction(change=True) as db:
            revision = self.journal.head(db)
            source = self.journal.read_profiles(db, revision)
            frame = RestorationReview(demand, previous_order=self.journal.remembered(db, demand),
                          withdrawn=self.journal.withdrawal_refs(db))

            for module in ORDER:
                profile, digest, rows = source.get(module.STAGE, (0, '', []))
                frame.inventory_profiles[module.STAGE] = {'version': profile, 'digest': digest[:16]}
                if module is INVENTORY:
                    fiber_alias_graph.prepare(frame, source.get(fiber_alias_graph.STAGE, (0, '', []))[2])
                    clues = tuple(frame.fiber_terms) + tuple(frame.internal.get('fallback_terms', ()))
                    frame.indexed = self.journal.find_refs(db, module.STAGE, profile, clues)
                module.evaluate(frame, rows)
            exposure = self.journal.record_lookup(db, demand, revision, frame.supplier_trace.get('remember'),
                                                  len(frame.order_lines), frame.supplier_trace.pop('allocation', None))
        for private_field in ('remember',):
            frame.supplier_trace.pop(private_field, None)
        return {'revision': revision, 'request': exposure, 'profiles': frame.inventory_profiles, 'result': frame.order_lines,
                'context': frame.supplier_trace, 'reasons': dict(sorted(frame.rejected_sheets.items()))}

    def feedback(self, raw, actor=None):
        raise ContractError('unsupported_feedback', 'this workflow does not allocate exposures')

    def status(self):
        with self.journal.transaction() as db:
            parent = self.journal.head(db)
            current = self.journal.read_profiles(db, parent)
            history = [dict(row) for row in db.execute('SELECT * FROM releases ORDER BY revision DESC LIMIT 15')]
            return {'revision': parent, 'history': history,
                    'withdrawn': sorted(self.journal.withdrawal_refs(db)),
                    'profiles': {stage: {'version': ver, 'rows': len(rows), 'digest': digest[:16]}
                                 for stage, (ver, digest, rows) in current.items()}}
