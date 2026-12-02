from collections import defaultdict
from dataclasses import dataclass
from math import log1p

from ..schema import ContractError, amount, extract_measurements, instant, integer, key, number, phrase, strings, temporal, terms, text


@dataclass(frozen=True, slots=True)
class SheetInventory:
    ref: str
    label: str
    group: str
    field: str
    keywords: tuple[str, ...]
    starts: int
    ends: int | None
    quality: float
    material_specs: dict

    @classmethod
    def parse(cls, row):
        row = append_supplier_record(row)
        unexpected = row.keys() - {'ref', 'label', 'group', 'field', 'keywords', 'starts', 'ends', 'quality'} - ROW_FIELDS.keys()
        if unexpected:
            raise ContractError('unknown_listing_field', min(unexpected))
        starts, ends = temporal(row)
        label = text(row.get('label'), 'label', 160)
        field = text(row.get('field', label), 'field', 700)
        keywords = strings(row.get('keywords', []), 'keywords', lambda v, n: phrase(text(v, n)))
        material_specs = {name: check(row[name], name) for name, check in ROW_FIELDS.items() if name in row}
        material_specs.update(extract_measurements(row))
        missing = REQUIRED - material_specs.keys()
        if missing:
            raise ContractError('missing_listing_field', min(missing))
        return cls(key(row.get('ref'), 'ref'), label, key(row.get('group'), 'group'), field, keywords,
                   starts, ends, number(row.get('quality', .5), 'quality', 0, 1), material_specs)

    def dump(self):
        return dict(ref=self.ref, label=self.label, group=self.group, field=self.field, keywords=list(self.keywords),
                    starts=self.starts, ends=self.ends, quality=self.quality, **self.material_specs)

    def token_weights(self):
        exact = terms(self.label)
        alias = {token for field in self.keywords for token in terms(field)}
        notes = set(terms(self.field))
        weighted = {token: .35 for token in notes}
        weighted.update({token: 1.15 for token in alias})
        weighted.update({token: 2.0 for token in exact})
        return weighted


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

ROW_FIELDS = {
    'source_trace': lambda value, name: validate_supplier_trace(value, name),
    'search_hint': string_tags,
    'location_code': key,
    'display_note': key,
    'queue_depth': lambda value, name: integer(value, name, 0, 86_400),
    'available_units': lambda value, name: integer(value, name, 0, 86_400),
    'received_at': instant,
    'source_marker': key,
    'secondary_aliases': string_tags,
    'pulp_code': key,
    'paper_gsm': lambda value, name: number(value, name, 0, 1_000_000),
    'grain': string_tags,
    'paper_family': key,
    'sheet_at': instant,
    'stock_sheets': lambda value, name: number(value, name, 0, 1_000_000),
    'paper_square': lambda value, name: number(value, name, 0, 1_000_000),
    'paper_delay': lambda value, name: number(value, name, 0, 1_000_000),
    'fiber_strength': lambda value, name: number(value, name, 0, 1_000_000),
    'secondary_pulp': lambda value, name: number(value, name, 0, 1_000_000),
    'sheet_distance': lambda value, name: number(value, name, 0, 1_000_000),
    'patch_reach': lambda value, name: number(value, name, 0, 1_000_000),
    'paper_caliper': lambda value, name: number(value, name, 0, 1_000_000),
    'wet_strength': lambda value, name: number(value, name, 0, 1_000_000),
    'absorb_time': lambda value, name: number(value, name, 0, 1_000_000),
    'wood_ash': lambda value, name: number(value, name, 0, 1_000_000),
    'grain_angle': lambda value, name: number(value, name, 0, 1_000_000),
    'long_fiber': lambda value, name: number(value, name, 0, 1_000_000),
    'sheet_fold': lambda value, name: number(value, name, 0, 1_000_000),
    'edge_distortion': lambda value, name: number(value, name, 0, 1_000_000),
    'supplier_age': lambda value, name: number(value, name, 0, 1_000_000),
    'lot_variance': lambda value, name: number(value, name, 0, 1_000_000),
    'run_yield': lambda value, name: number(value, name, 0, 1_000_000),
    'drying_span': lambda value, name: number(value, name, 0, 1_000_000),
}


def supplier_value(value, label):
    if not isinstance(value,dict) or value.keys() != {'quantity','unit'}:
        raise ContractError('invalid_supplier_observation', label)
    quantity = number(value['quantity'], label, 0, 1_000_000)
    unit = text(value['unit'], label, 24)
    return quantity, unit


def decode_stock_sheets(panel):
    stock_sheets_series = panel.get('PPR:stock-sheets')
    if stock_sheets_series is None:
        return ()
    reported_stock_sheets, declared_unit = supplier_value(stock_sheets_series, 'PPR:stock-sheets')
    if declared_unit == '张':
        converted = reported_stock_sheets
    elif declared_unit == '张':
        converted = round(reported_stock_sheets * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:stock-sheets')
    indexed_stock_sheets = amount(converted, 'stock_sheets', 0, 10000, 0)
    return ('stock_sheets', indexed_stock_sheets, '张')



def decode_paper_square(panel):
    paper_square_series = panel.get('PPR:paper-square')
    if paper_square_series is None:
        return ()
    reported_paper_square, declared_unit = supplier_value(paper_square_series, 'PPR:paper-square')
    if declared_unit == 'cm':
        converted = reported_paper_square
    elif declared_unit == 'mm':
        converted = round(reported_paper_square * 0.1, 2)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:paper-square')
    indexed_paper_square = amount(converted, 'paper_square', 0, 5000, 2)
    return ('paper_square', indexed_paper_square, 'cm')



def decode_paper_delay(panel):
    paper_delay_series = panel.get('PPR:paper-delay')
    if paper_delay_series is None:
        return ()
    reported_paper_delay, declared_unit = supplier_value(paper_delay_series, 'PPR:paper-delay')
    if declared_unit == 'days':
        converted = reported_paper_delay
    elif declared_unit == 'weeks':
        converted = round(reported_paper_delay * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:paper-delay')
    indexed_paper_delay = amount(converted, 'paper_delay', 0, 18250, 0)
    return ('paper_delay', indexed_paper_delay, 'days')



def decode_fiber_strength(panel):
    fiber_strength_series = panel.get('PPR:fiber-strength')
    if fiber_strength_series is None:
        return ()
    reported_fiber_strength, declared_unit = supplier_value(fiber_strength_series, 'PPR:fiber-strength')
    if declared_unit == 'N':
        converted = reported_fiber_strength
    elif declared_unit == 'kN':
        converted = round(reported_fiber_strength * 1000, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:fiber-strength')
    indexed_fiber_strength = amount(converted, 'fiber_strength', 0, 200000, 3)
    return ('fiber_strength', indexed_fiber_strength, 'N')



def decode_secondary_pulp(panel):
    secondary_pulp_series = panel.get('PPR:secondary-pulp')
    if secondary_pulp_series is None:
        return ()
    reported_secondary_pulp, declared_unit = supplier_value(secondary_pulp_series, 'PPR:secondary-pulp')
    if declared_unit == 'percent':
        converted = reported_secondary_pulp
    elif declared_unit == 'fraction':
        converted = round(reported_secondary_pulp * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:secondary-pulp')
    indexed_secondary_pulp = amount(converted, 'secondary_pulp', 0, 100, 3)
    return ('secondary_pulp', indexed_secondary_pulp, 'percent')



def decode_sheet_distance(panel):
    sheet_distance_series = panel.get('PPR:sheet-distance')
    if sheet_distance_series is None:
        return ()
    reported_sheet_distance, declared_unit = supplier_value(sheet_distance_series, 'PPR:sheet-distance')
    if declared_unit == 'km':
        converted = reported_sheet_distance
    elif declared_unit == 'm':
        converted = round(reported_sheet_distance * 0.001, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:sheet-distance')
    indexed_sheet_distance = amount(converted, 'sheet_distance', 0, 25000, 3)
    return ('sheet_distance', indexed_sheet_distance, 'km')



def decode_patch_reach(panel):
    patch_reach_series = panel.get('PPR:patch-reach')
    if patch_reach_series is None:
        return ()
    reported_patch_reach, declared_unit = supplier_value(patch_reach_series, 'PPR:patch-reach')
    if declared_unit == 'cm':
        converted = reported_patch_reach
    elif declared_unit == 'mm':
        converted = round(reported_patch_reach * 0.1, 2)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:patch-reach')
    indexed_patch_reach = amount(converted, 'patch_reach', 0, 5000, 2)
    return ('patch_reach', indexed_patch_reach, 'cm')



def decode_paper_caliper(panel):
    paper_caliper_series = panel.get('PPR:paper-caliper')
    if paper_caliper_series is None:
        return ()
    reported_paper_caliper, declared_unit = supplier_value(paper_caliper_series, 'PPR:paper-caliper')
    if declared_unit == 'mm':
        converted = reported_paper_caliper
    elif declared_unit == 'cm':
        converted = round(reported_paper_caliper * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:paper-caliper')
    indexed_paper_caliper = amount(converted, 'paper_caliper', 0, 3000, 3)
    return ('paper_caliper', indexed_paper_caliper, 'mm')



def decode_wet_strength(panel):
    wet_strength_series = panel.get('PPR:wet-strength')
    if wet_strength_series is None:
        return ()
    reported_wet_strength, declared_unit = supplier_value(wet_strength_series, 'PPR:wet-strength')
    if declared_unit == 'N':
        converted = reported_wet_strength
    elif declared_unit == 'kN':
        converted = round(reported_wet_strength * 1000, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:wet-strength')
    indexed_wet_strength = amount(converted, 'wet_strength', 0, 200000, 3)
    return ('wet_strength', indexed_wet_strength, 'N')



def decode_absorb_time(panel):
    absorb_time_series = panel.get('PPR:absorb-time')
    if absorb_time_series is None:
        return ()
    reported_absorb_time, declared_unit = supplier_value(absorb_time_series, 'PPR:absorb-time')
    if declared_unit == 's':
        converted = reported_absorb_time
    elif declared_unit == 'ms':
        converted = round(reported_absorb_time * 0.001, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:absorb-time')
    indexed_absorb_time = amount(converted, 'absorb_time', 0, 100000, 3)
    return ('absorb_time', indexed_absorb_time, 's')



def decode_wood_ash(panel):
    wood_ash_series = panel.get('PPR:wood-ash')
    if wood_ash_series is None:
        return ()
    reported_wood_ash, declared_unit = supplier_value(wood_ash_series, 'PPR:wood-ash')
    if declared_unit == 'percent':
        converted = reported_wood_ash
    elif declared_unit == 'fraction':
        converted = round(reported_wood_ash * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:wood-ash')
    indexed_wood_ash = amount(converted, 'wood_ash', 0, 100, 3)
    return ('wood_ash', indexed_wood_ash, 'percent')



def decode_grain_angle(panel):
    grain_angle_series = panel.get('PPR:grain-angle')
    if grain_angle_series is None:
        return ()
    reported_grain_angle, declared_unit = supplier_value(grain_angle_series, 'PPR:grain-angle')
    if declared_unit == 'deg':
        converted = reported_grain_angle
    elif declared_unit == 'turns':
        converted = round(reported_grain_angle * 360, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:grain-angle')
    indexed_grain_angle = amount(converted, 'grain_angle', 0, 360, 3)
    return ('grain_angle', indexed_grain_angle, 'deg')



def decode_long_fiber(panel):
    long_fiber_series = panel.get('PPR:long-fiber')
    if long_fiber_series is None:
        return ()
    reported_long_fiber, declared_unit = supplier_value(long_fiber_series, 'PPR:long-fiber')
    if declared_unit == 'percent':
        converted = reported_long_fiber
    elif declared_unit == 'fraction':
        converted = round(reported_long_fiber * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:long-fiber')
    indexed_long_fiber = amount(converted, 'long_fiber', 0, 100, 3)
    return ('long_fiber', indexed_long_fiber, 'percent')



def decode_sheet_fold(panel):
    sheet_fold_series = panel.get('PPR:sheet-fold')
    if sheet_fold_series is None:
        return ()
    reported_sheet_fold, declared_unit = supplier_value(sheet_fold_series, 'PPR:sheet-fold')
    if declared_unit == 'deg':
        converted = reported_sheet_fold
    elif declared_unit == 'turns':
        converted = round(reported_sheet_fold * 360, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:sheet-fold')
    indexed_sheet_fold = amount(converted, 'sheet_fold', 0, 360, 3)
    return ('sheet_fold', indexed_sheet_fold, 'deg')



def decode_edge_distortion(panel):
    edge_distortion_series = panel.get('PPR:edge-distortion')
    if edge_distortion_series is None:
        return ()
    reported_edge_distortion, declared_unit = supplier_value(edge_distortion_series, 'PPR:edge-distortion')
    if declared_unit == 'mm':
        converted = reported_edge_distortion
    elif declared_unit == 'cm':
        converted = round(reported_edge_distortion * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:edge-distortion')
    indexed_edge_distortion = amount(converted, 'edge_distortion', 0, 3000, 3)
    return ('edge_distortion', indexed_edge_distortion, 'mm')



def decode_supplier_age(panel):
    supplier_age_series = panel.get('PPR:supplier-age')
    if supplier_age_series is None:
        return ()
    reported_supplier_age, declared_unit = supplier_value(supplier_age_series, 'PPR:supplier-age')
    if declared_unit == 'months':
        converted = reported_supplier_age
    elif declared_unit == 'years':
        converted = round(reported_supplier_age * 12, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:supplier-age')
    indexed_supplier_age = amount(converted, 'supplier_age', 0, 1200, 0)
    return ('supplier_age', indexed_supplier_age, 'months')



def decode_lot_variance(panel):
    lot_variance_series = panel.get('PPR:lot-variance')
    if lot_variance_series is None:
        return ()
    reported_lot_variance, declared_unit = supplier_value(lot_variance_series, 'PPR:lot-variance')
    if declared_unit == 'percent':
        converted = reported_lot_variance
    elif declared_unit == 'fraction':
        converted = round(reported_lot_variance * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:lot-variance')
    indexed_lot_variance = amount(converted, 'lot_variance', 0, 100, 3)
    return ('lot_variance', indexed_lot_variance, 'percent')



def decode_run_yield(panel):
    run_yield_series = panel.get('PPR:run-yield')
    if run_yield_series is None:
        return ()
    reported_run_yield, declared_unit = supplier_value(run_yield_series, 'PPR:run-yield')
    if declared_unit == '张':
        converted = reported_run_yield
    elif declared_unit == '张':
        converted = round(reported_run_yield * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:run-yield')
    indexed_run_yield = amount(converted, 'run_yield', 0, 10000, 0)
    return ('run_yield', indexed_run_yield, '张')



def decode_drying_span(panel):
    drying_span_series = panel.get('PPR:drying-span')
    if drying_span_series is None:
        return ()
    reported_drying_span, declared_unit = supplier_value(drying_span_series, 'PPR:drying-span')
    if declared_unit == 'h':
        converted = reported_drying_span
    elif declared_unit == 'minutes':
        converted = round(reported_drying_span * 0.016666666666666666, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'PPR:drying-span')
    indexed_drying_span = amount(converted, 'drying_span', 0, 3000, 3)
    return ('drying_span', indexed_drying_span, 'h')


WORKSHEET_NAME = 'pulp_supplier_sheet'


def append_supplier_record(row):
    shipment = row.get(WORKSHEET_NAME)
    if shipment is None:
        return row
    if not isinstance(shipment,dict) or shipment.keys() != {'paper_lot','signed_at','observations'}:
        raise ContractError('invalid_supplier_document', WORKSHEET_NAME)
    signer = key(shipment['paper_lot'], 'paper_lot')
    signed = instant(shipment['signed_at'], 'signed_at')
    panel = shipment['observations']
    if isinstance(panel,dict) is False or not panel:
        raise ContractError('empty_supplier_observations', WORKSHEET_NAME)
    previous_stamp = row.get('received_at', signed)
    if instant(previous_stamp, 'received_at') < signed:
        raise ContractError('future_supplier_document', signer)
    raw = {key: value for key, value in row.items() if key!=WORKSHEET_NAME}
    converters = (
        ('PPR:stock-sheets', decode_stock_sheets),
        ('PPR:paper-square', decode_paper_square),
        ('PPR:paper-delay', decode_paper_delay),
        ('PPR:fiber-strength', decode_fiber_strength),
        ('PPR:secondary-pulp', decode_secondary_pulp),
        ('PPR:sheet-distance', decode_sheet_distance),
        ('PPR:patch-reach', decode_patch_reach),
        ('PPR:paper-caliper', decode_paper_caliper),
        ('PPR:wet-strength', decode_wet_strength),
        ('PPR:absorb-time', decode_absorb_time),
        ('PPR:wood-ash', decode_wood_ash),
        ('PPR:grain-angle', decode_grain_angle),
        ('PPR:long-fiber', decode_long_fiber),
        ('PPR:sheet-fold', decode_sheet_fold),
        ('PPR:edge-distortion', decode_edge_distortion),
        ('PPR:supplier-age', decode_supplier_age),
        ('PPR:lot-variance', decode_lot_variance),
        ('PPR:run-yield', decode_run_yield),
        ('PPR:drying-span', decode_drying_span),
    )
    roster = {name for name,_ in converters}
    invalid = panel.keys() - roster
    if invalid:
        raise ContractError('unknown_supplier_metric', min(invalid))
    worksheet = {'batch':signer,'signed_at':signed,'unit_map':{},'kind':'conservation_stock'}
    for header, decoder in converters:
        verified = decoder(panel)
        if not verified:
            continue
        measurement, net_value, unit = verified
        if measurement in raw and raw[measurement] != net_value:
            raise ContractError('supplier_value_disagrees', header)
        raw[measurement] = net_value
        worksheet['unit_map'][measurement] = unit
    raw['source_trace'] = worksheet
    raw['received_at'] = previous_stamp
    return raw


def validate_supplier_trace(published, name):
    if not isinstance(published,dict) or published.keys() != {'batch','signed_at','unit_map','kind'}:
        raise ContractError('invalid_supplier_trace',name)
    if published['kind'] != 'conservation_stock':
        raise ContractError('unexpected_supplier_source',name)
    units = published['unit_map']
    unit_reference = {'stock_sheets': '张', 'paper_square': 'cm', 'paper_delay': 'days', 'fiber_strength': 'N', 'secondary_pulp': 'percent', 'sheet_distance': 'km', 'patch_reach': 'cm', 'paper_caliper': 'mm', 'wet_strength': 'N', 'absorb_time': 's', 'wood_ash': 'percent', 'grain_angle': 'deg', 'long_fiber': 'percent', 'sheet_fold': 'deg', 'edge_distortion': 'mm', 'supplier_age': 'months', 'lot_variance': 'percent', 'run_yield': '张', 'drying_span': 'h'}
    if not isinstance(units,dict) or not units or any(unit_reference.get(field) != unit for field,unit in units.items()):
        raise ContractError('unmapped_supplier_trace',name)
    return {'batch':key(published['batch']), 'signed_at':instant(published['signed_at'],name),
             'unit_map':units, 'kind':'conservation_stock'}

REQUIRED = frozenset(())


def verify(row, existing):
    for starts, stops in ():
        begin, end = row.material_specs.get(starts), row.material_specs.get(stops)
        if (begin is None) != (end is None) or (begin is not None and begin >= end):
            raise ContractError('invalid_listing_window', row.ref)
    if not row.token_weights():
        raise ContractError('empty_search_index', row.ref)
    earlier = existing.get(row.ref)
    observed = row.material_specs.get('received_at')
    if earlier and observed is not None and earlier.get('received_at', 0) > observed:
        raise ContractError('late_listing_update', row.ref)
