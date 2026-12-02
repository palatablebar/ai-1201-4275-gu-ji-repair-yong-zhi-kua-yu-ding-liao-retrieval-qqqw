from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import re
import time
import unicodedata


class ContractError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def checksum(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def phrase(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(normalized.split())


def terms(value):
    return tuple(dict.fromkeys(re.findall(r'[^\W_]+', phrase(value))))


def text(value, field, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError('invalid_text', field)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ContractError('invalid_text', field)
    return value.strip()


def key(value, name='key'):
    value = text(value, name, 96)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}', value):
        raise ContractError('invalid_key', name)
    return value


def integer(value, name, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ContractError('invalid_integer', name)
    return value


def number(value, name, lower, upper):
    if type(value) not in (float, int) or not lower <= value <= upper:
        raise ContractError('invalid_number', name)
    return float(value)


def choices(value, name, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ContractError('invalid_choice', name)
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ContractError('invalid_boolean', name)
    return value


def strings(value, name, normalizer=text):
    if not isinstance(value, (list, tuple)) or len(value) > 32:
        raise ContractError('invalid_list', name)
    return tuple(dict.fromkeys(normalizer(item, name) for item in value))


def instant(value, name):
    return integer(value, name, 0, 32_503_680_000)


def temporal(row):
    begin = instant(row.get('starts', 0), 'starts')
    end = row.get('ends')
    if end is not None and instant(end, 'ends') <= begin:
        raise ContractError('invalid_window', 'ends must be strictly later than starts')
    return begin, end


@dataclass(frozen=True, slots=True)
class PaperInquiry:
    query: str
    at: int
    actor: str
    scope: str
    limit: int
    material_specs: dict
    thread: str | None

    @classmethod
    def parse(cls, raw, actor=None):
        unknown = raw.keys() - {'query', 'at', 'actor', 'scope', 'limit', 'facts', 'thread'}
        if unknown:
            raise ContractError('unknown_request_field', min(unknown))
        material_specs = raw.get('facts', {})
        if not isinstance(material_specs, dict) or len(material_specs) > 24:
            raise ContractError('invalid_facts', 'facts must be an object with at most 24 fields')
        claimed_actor = raw.get('actor', actor or 'operator')
        if actor is not None and claimed_actor != actor:
            raise ContractError('actor_mismatch', 'the request actor is determined by the gateway')
        return cls(
            text(raw.get('query'), 'query', 480),
            instant(raw.get('at', int(time.time())), 'at'),
            key(claimed_actor, 'actor'),
            key(raw.get('scope', 'desk'), 'scope'),
            integer(raw.get('limit', 5), 'limit', 1, 20),
            validate_request_filters(material_specs),
            key(raw['thread'], 'thread') if raw.get('thread') is not None else None,
        )


@dataclass(frozen=True, slots=True)
class FiberStock:
    ref: str
    label: str
    group: str
    material_specs: dict
    votes: tuple[tuple[str, float], ...] = ()

    @property
    def score(self):
        return math.fsum(weight for _, weight in self.votes)

    def vote(self, name, amount, **updates):
        return replace(self, votes=(*self.votes, (name, amount)), material_specs=self.material_specs | updates)

    def deliver(self, fields):
        result = {'ref': self.ref, 'label': self.label, 'group': self.group, 'score': round(self.score, 8),
                  'signals': {key: round(weight, 8) for key, weight in self.votes}}
        result.update({name: self.material_specs[name] for name in fields if name in self.material_specs})
        return result


@dataclass(slots=True)
class RestorationReview:
    demand: PaperInquiry
    fiber_terms: tuple[str, ...] = ()
    eligible_sheets: dict[str, FiberStock] = field(default_factory=dict)
    rejected_sheets: Counter = field(default_factory=Counter)
    inventory_profiles: dict = field(default_factory=dict)
    previous_order: dict = field(default_factory=dict)
    feedback: dict = field(default_factory=dict)
    internal: dict = field(default_factory=dict)
    indexed: set[str] | None = None
    withdrawn: set[str] = field(default_factory=set)
    supplier_trace: dict = field(default_factory=dict)
    order_lines: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.fiber_terms = self.fiber_terms or terms(self.demand.query)

    def reject(self, reference, reason):
        if self.eligible_sheets.pop(reference, None) is not None:
            self.rejected_sheets[reason] += 1

    def ordered(self):
        return sorted(self.eligible_sheets.values(), key=lambda entry: (-entry.score, entry.ref))


def active(row, at):
    return row.starts <= at and (row.ends is None or at < row.ends)



def amount(raw, label, minimum, maximum, precision):
    measurement = number(raw, label, minimum, maximum)
    quantized = round(measurement, precision)
    if abs(quantized - measurement) > 1e-9:
        raise ContractError('invalid_precision', label)
    return quantized


def measurements(raw, name):
    if not isinstance(raw, (list,tuple)) or len(raw) != 3:
        raise ContractError('invalid_dimensions', name)
    return tuple(amount(edge, name, .1, 2000, 2) for edge in raw)


def validate_request_filters(submitted):
    checked = {}
    if 'original_fiber' in submitted:
        original_fiber = submitted['original_fiber']
        checked['original_fiber'] = text(original_fiber, 'original_fiber', 120)
    if 'grain_requested' in submitted:
        grain_requested = submitted['grain_requested']
        checked['grain_requested'] = (text(grain_requested, 'grain_requested', 96) if isinstance(grain_requested, str) else strings(grain_requested, 'grain_requested'))
    if 'required_gsm' in submitted:
        required_gsm = submitted['required_gsm']
        checked['required_gsm'] = number(required_gsm, 'required_gsm', 0, 1_000_000)
    if 'intake_at' in submitted:
        intake_at = submitted['intake_at']
        checked['intake_at'] = instant(intake_at, 'intake_at')
    if 'catalogue_label' in submitted:
        catalogue_label = submitted['catalogue_label']
        checked['catalogue_label'] = text(catalogue_label, 'catalogue_label', 120)
    if 'min_stock_sheets' in submitted:
        min_stock_sheets = submitted['min_stock_sheets']
        checked['min_stock_sheets'] = amount(min_stock_sheets, 'min_stock_sheets', 0, 10000, 0)
    if 'preferred_square' in submitted:
        preferred_square = submitted['preferred_square']
        checked['preferred_square'] = amount(preferred_square, 'preferred_square', 0, 5000, 2)
    if 'max_paper_delay' in submitted:
        max_paper_delay = submitted['max_paper_delay']
        checked['max_paper_delay'] = amount(max_paper_delay, 'max_paper_delay', 0, 18250, 0)
    if 'min_fiber_strength' in submitted:
        min_fiber_strength = submitted['min_fiber_strength']
        checked['min_fiber_strength'] = amount(min_fiber_strength, 'min_fiber_strength', 0, 200000, 3)
    if 'max_secondary_pulp' in submitted:
        max_secondary_pulp = submitted['max_secondary_pulp']
        checked['max_secondary_pulp'] = amount(max_secondary_pulp, 'max_secondary_pulp', 0, 100, 3)
    if 'max_source_distance' in submitted:
        max_source_distance = submitted['max_source_distance']
        checked['max_source_distance'] = amount(max_source_distance, 'max_source_distance', 0, 25000, 3)
    if 'required_patch_reach' in submitted:
        required_patch_reach = submitted['required_patch_reach']
        checked['required_patch_reach'] = amount(required_patch_reach, 'required_patch_reach', 0, 5000, 2)
    if 'wanted_caliper' in submitted:
        wanted_caliper = submitted['wanted_caliper']
        checked['wanted_caliper'] = amount(wanted_caliper, 'wanted_caliper', 0, 3000, 3)
    if 'minimum_wet_strength' in submitted:
        minimum_wet_strength = submitted['minimum_wet_strength']
        checked['minimum_wet_strength'] = amount(minimum_wet_strength, 'minimum_wet_strength', 0, 200000, 3)
    if 'target_absorb_time' in submitted:
        target_absorb_time = submitted['target_absorb_time']
        checked['target_absorb_time'] = amount(target_absorb_time, 'target_absorb_time', 0, 100000, 3)
    if 'max_wood_ash' in submitted:
        max_wood_ash = submitted['max_wood_ash']
        checked['max_wood_ash'] = amount(max_wood_ash, 'max_wood_ash', 0, 100, 3)
    if 'desired_grain_angle' in submitted:
        desired_grain_angle = submitted['desired_grain_angle']
        checked['desired_grain_angle'] = amount(desired_grain_angle, 'desired_grain_angle', 0, 360, 3)
    if 'min_long_fiber' in submitted:
        min_long_fiber = submitted['min_long_fiber']
        checked['min_long_fiber'] = amount(min_long_fiber, 'min_long_fiber', 0, 100, 3)
    if 'max_sheet_fold' in submitted:
        max_sheet_fold = submitted['max_sheet_fold']
        checked['max_sheet_fold'] = amount(max_sheet_fold, 'max_sheet_fold', 0, 360, 3)
    if 'max_edge_distortion' in submitted:
        max_edge_distortion = submitted['max_edge_distortion']
        checked['max_edge_distortion'] = amount(max_edge_distortion, 'max_edge_distortion', 0, 3000, 3)
    if 'max_source_age' in submitted:
        max_source_age = submitted['max_source_age']
        checked['max_source_age'] = amount(max_source_age, 'max_source_age', 0, 1200, 0)
    if 'max_lot_variance' in submitted:
        max_lot_variance = submitted['max_lot_variance']
        checked['max_lot_variance'] = amount(max_lot_variance, 'max_lot_variance', 0, 100, 3)
    if 'minimum_run_yield' in submitted:
        minimum_run_yield = submitted['minimum_run_yield']
        checked['minimum_run_yield'] = amount(minimum_run_yield, 'minimum_run_yield', 0, 10000, 0)
    if 'drying_target' in submitted:
        drying_target = submitted['drying_target']
        checked['drying_target'] = amount(drying_target, 'drying_target', 0, 3000, 3)
    extras = submitted.keys() - checked.keys()
    if extras:
        raise ContractError('unknown_business_field', min(extras))
    return checked

def extract_measurements(row):
    resolved = {}
    if 'stock_sheets' in row:
        stock_sheets = row['stock_sheets']
        resolved['stock_sheets'] = amount(stock_sheets, 'stock_sheets', 0, 10000, 0)
    if 'paper_square' in row:
        paper_square = row['paper_square']
        resolved['paper_square'] = amount(paper_square, 'paper_square', 0, 5000, 2)
    if 'paper_delay' in row:
        paper_delay = row['paper_delay']
        resolved['paper_delay'] = amount(paper_delay, 'paper_delay', 0, 18250, 0)
    if 'fiber_strength' in row:
        fiber_strength = row['fiber_strength']
        resolved['fiber_strength'] = amount(fiber_strength, 'fiber_strength', 0, 200000, 3)
    if 'secondary_pulp' in row:
        secondary_pulp = row['secondary_pulp']
        resolved['secondary_pulp'] = amount(secondary_pulp, 'secondary_pulp', 0, 100, 3)
    if 'sheet_distance' in row:
        sheet_distance = row['sheet_distance']
        resolved['sheet_distance'] = amount(sheet_distance, 'sheet_distance', 0, 25000, 3)
    if 'patch_reach' in row:
        patch_reach = row['patch_reach']
        resolved['patch_reach'] = amount(patch_reach, 'patch_reach', 0, 5000, 2)
    if 'paper_caliper' in row:
        paper_caliper = row['paper_caliper']
        resolved['paper_caliper'] = amount(paper_caliper, 'paper_caliper', 0, 3000, 3)
    if 'wet_strength' in row:
        wet_strength = row['wet_strength']
        resolved['wet_strength'] = amount(wet_strength, 'wet_strength', 0, 200000, 3)
    if 'absorb_time' in row:
        absorb_time = row['absorb_time']
        resolved['absorb_time'] = amount(absorb_time, 'absorb_time', 0, 100000, 3)
    if 'wood_ash' in row:
        wood_ash = row['wood_ash']
        resolved['wood_ash'] = amount(wood_ash, 'wood_ash', 0, 100, 3)
    if 'grain_angle' in row:
        grain_angle = row['grain_angle']
        resolved['grain_angle'] = amount(grain_angle, 'grain_angle', 0, 360, 3)
    if 'long_fiber' in row:
        long_fiber = row['long_fiber']
        resolved['long_fiber'] = amount(long_fiber, 'long_fiber', 0, 100, 3)
    if 'sheet_fold' in row:
        sheet_fold = row['sheet_fold']
        resolved['sheet_fold'] = amount(sheet_fold, 'sheet_fold', 0, 360, 3)
    if 'edge_distortion' in row:
        edge_distortion = row['edge_distortion']
        resolved['edge_distortion'] = amount(edge_distortion, 'edge_distortion', 0, 3000, 3)
    if 'supplier_age' in row:
        supplier_age = row['supplier_age']
        resolved['supplier_age'] = amount(supplier_age, 'supplier_age', 0, 1200, 0)
    if 'lot_variance' in row:
        lot_variance = row['lot_variance']
        resolved['lot_variance'] = amount(lot_variance, 'lot_variance', 0, 100, 3)
    if 'run_yield' in row:
        run_yield = row['run_yield']
        resolved['run_yield'] = amount(run_yield, 'run_yield', 0, 10000, 0)
    if 'drying_span' in row:
        drying_span = row['drying_span']
        resolved['drying_span'] = amount(drying_span, 'drying_span', 0, 3000, 3)
    return resolved
