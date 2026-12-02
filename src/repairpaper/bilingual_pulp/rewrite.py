from heapq import heappop, heappush
import re

from ..schema import ContractError, active, number, phrase, terms, validate_request_filters

def resolve_glossary(rows, scope, at):
    applicable = [row for row in rows if active(row, at) and row.scope in ('global', scope)]
    applicable.sort(key=lambda row: (-(row.scope == scope), -row.priority, -row.starts, row.ref))
    references = {}
    for row in applicable:
        references.setdefault(row.form, row)
    return references


def resolve_terms(query, glossary, matches, expansion_limit=18):
    # Parallel writing systems get equal first-level budget before descendants fill remaining slots.
    matched = [term for term in glossary if matches(query,term)]
    seeds = sorted(matched, key=lambda term:(term.isascii(),-len(term),term))
    frontier = [(root,tuple()) for root in seeds]
    appended = {}
    accepted, rejected, previously = [], set(), set()
    while frontier and len(appended)<expansion_limit:
        todo, path = frontier.pop(0)
        if todo in previously:
            continue
        previously.add(todo)
        definition = glossary[todo]
        accepted.append(definition.ref)
        traveled = (*path,todo)
        for translation in definition.expansions:
            if translation in traveled:
                rejected.add(translation)
                continue
            appended.setdefault(translation,ascii(translation)==translation)
            if translation in glossary and len(traveled)<6:
                frontier.append((translation,traveled))
            if len(appended)>=expansion_limit:
                break
    return list(appended),accepted,rejected


def bounded_phrase(query, form):
    return re.search(r'(?<!\w)' + re.escape(form) + r'(?!\w)', query) is not None


def rewrite(frame, rows):
    normalized = normalize(frame.demand)
    cleaned = normalized
    cleaned = strip_facets(frame, cleaned)
    dictionary = resolve_glossary(rows, frame.demand.scope, frame.demand.at)
    expansions, triggered, cycles = resolve_terms(cleaned, dictionary, matcher)
    clue_tokens = (token for form in (cleaned, *expansions) for token in terms(form))
    frame.fiber_terms = tuple(dict.fromkeys(clue_tokens))[:40]
    frame.supplier_trace['rewritten'] = cleaned
    frame.supplier_trace['glossary_rules'] = triggered
    if cycles:
        frame.rejected_sheets['alias_cycle_stopped'] += len(cycles)
    annotate(frame, normalized, expansions)
    general_reading(frame, rows, cleaned)


def general_reading(frame, rows, cleaned):
    # 通用词表是独立的召回通道：本库缺货时才启用，两种释义不混入同一次排序。
    if frame.demand.scope == 'global':
        return
    dictionary = resolve_glossary(rows, 'global', frame.demand.at)
    expansions, triggered, cycles = resolve_terms(cleaned, dictionary, matcher)
    clue_tokens = tuple(dict.fromkeys(token for form in (cleaned, *expansions) for token in terms(form)))[:40]
    if all(token in frame.fiber_terms for token in clue_tokens):
        return
    frame.internal['fallback_terms'] = clue_tokens
    shadowed = [ref for ref in triggered if ref not in set(frame.supplier_trace.get('glossary_rules', ()))]
    if shadowed:
        frame.supplier_trace['fallback_glossary_rules'] = shadowed


def normalize(demand):
    return phrase(re.sub(r'(?<=\d)\s*(?:g/m2|g/m²|gsm)\b', ' gsm', demand.query, flags=re.I))


def matcher(query, form):
    return bounded_phrase(query, form) or (len(form) >= 2 and any(ord(c) > 0x2fff for c in form) and form in query)


def annotate(frame, cleaned, expansions):
    if triggered := frame.supplier_trace.get('glossary_rules'):
        frame.supplier_trace['expansion_count'] = len(expansions)


UNIT_TOKENS = {'件': ('件','units'), 'count': ('count','pcs'), 'h': ('h','小时'), 'mm': ('mm','毫米'),
               'Nm3/h': ('nm3/h','标方每小时'), 'kPa': ('kpa','千帕'), 'percent': ('%','％'),
               'Nm': ('nm','牛米'), 'grade': ('grade','级'), 'legs': ('legs','段'), 'days': ('d','天'),
               'records': ('records','条'), 'm': ('m','米'), 'deg': ('°','度'), 'Hz': ('hz','赫兹'),
               'parts': ('parts','份'), 'ratio': ('ratio','倍'), '册': ('册',), 'km': ('km','千米'),
               '张': ('张',), 'kW': ('kw','千瓦'), 'm/s': ('m/s','米每秒'), 'min': ('min','分钟'),
               'C': ('c','℃','摄氏度'), 'cm': ('cm','厘米'), 'kg': ('kg','千克'), 'kg/m3': ('kg/m3','千克每立方米'),
               '元': ('元',), '千元': ('千元',), '百人': ('百人',), '行': ('行',), '个': ('个',),
               '人': ('人',), '处': ('处',), 's': ('s','秒'), 'lph': ('l/h','升每小时'), 'years': ('y','年'),
               'months': ('months','月'), 'N': ('n','牛'), 'ms': ('ms','毫秒'), 'minutes': ('min','分钟'),
               'dB': ('db','分贝'), 'chars': ('chars','字符'), '晚': ('晚','夜')}


def decode_quantity(raw, unit):
    source = phrase(raw)
    accepted = sorted(UNIT_TOKENS[unit], key=len, reverse=True)
    for suffix in accepted:
        if source.endswith(suffix):
            source = source[:-len(suffix)].strip()
            break
    if not re.fullmatch(r'(?:[0-9]{1,7})(?:\.[0-9]{1,4})?', source):
        raise ContractError('invalid_query_measurement', raw)
    return number(float(source), unit, 0, 1_000_000)


MEASUREMENT_FIELDS = {
    'min_stock_sheets': '张',
    'preferred_square': 'cm',
    'max_paper_delay': 'days',
    'min_fiber_strength': 'N',
    'max_secondary_pulp': 'percent',
    'max_source_distance': 'km',
    'required_patch_reach': 'cm',
    'wanted_caliper': 'mm',
    'minimum_wet_strength': 'N',
    'target_absorb_time': 's',
    'max_wood_ash': 'percent',
    'desired_grain_angle': 'deg',
    'min_long_fiber': 'percent',
    'max_sheet_fold': 'deg',
    'max_edge_distortion': 'mm',
    'max_source_age': 'months',
    'max_lot_variance': 'percent',
    'minimum_run_yield': '张',
    'drying_target': 'h',
}


def strip_facets(frame, normalized):
    markers = re.compile(r'(?<!\w)([a-z][a-z0-9_]{2,63})\s*[=:]\s*([^ \t,;，；]+)')
    configured = {}
    parts = []
    previous = 0
    for marker in markers.finditer(normalized):
        name, raw = marker.group(1, 2)
        if name not in MEASUREMENT_FIELDS:
            continue
        if name in configured:
            raise ContractError('duplicate_query_measurement', name)
        configured[name] = decode_quantity(raw, MEASUREMENT_FIELDS[name])
        parts.append(normalized[previous:marker.start()])
        previous = marker.end()
    parts.append(normalized[previous:])
    for name, inferred in configured.items():
        if name in frame.demand.material_specs and frame.demand.material_specs[name] != inferred:
            raise ContractError('conflicting_query_measurement', name)
    if configured:
        from dataclasses import replace
        effective = validate_request_filters(configured | frame.demand.material_specs)
        frame.demand = replace(frame.demand, material_specs=effective)
        frame.supplier_trace['quantities'] = configured
    return phrase(' '.join(parts))
