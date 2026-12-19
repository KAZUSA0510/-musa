"""Compare actual slide packages with the prescribed template and protected input slides."""

import argparse
from pathlib import Path

from deck import NS, P, inventory, load, package, parse, q, relations, rp, save, sha


def protected_parts(data, roots):
    parts = set()
    pending = list(roots)
    while pending:
        part = pending.pop()
        if part in parts or part not in data:
            continue
        if part.startswith('ppt/slides/') and part not in roots:
            continue
        parts.add(part)
        relationship = rp(part)
        if relationship in data:
            parts.add(relationship)
            pending.extend(relations(data, part).values())
    return parts


def template_parts(data):
    links = relations(data, P)
    masters = [part for part in links.values() if '/slideMasters/' in part]
    parts = protected_parts(data, masters)
    for font in parse(data[P]).findall('.//p:embeddedFontLst//*[@r:id]', NS):
        part = links.get(font.get(q('r:id')))
        if part in data:
            parts.add(part)
    return parts


def compare_parts(source, output, parts):
    return {
        'matched': sum(p in output and source[p] == output[p] for p in parts),
        'missing': sorted(p for p in parts if p not in output),
        'different': sorted(p for p in parts if p in output and source[p] != output[p]),
    }


def compare(plan, deck_path, data=None):
    data = package(deck_path) if data is None else data
    actual = inventory(data)
    result = {
        'deck_sha256': sha(Path(deck_path).read_bytes()),
        'flags': [], 'pages': [], 'protected_pages': [],
        'scope': 'Byte comparison detects template or protected-part differences. Review serialization-only changes separately.',
    }
    flags = result['flags']
    template_path = plan.get('template') or plan.get('start')
    template_data = package(template_path) if template_path else None
    template = inventory(template_data) if template_data else None
    if template and actual['size_emu'] != template['size_emu']:
        flags.append('slide dimensions differ from template')
    if len(actual['slides']) != len(plan['pages']):
        flags.append('output count differs from page plan')
    if len(actual['slides']) != plan.get('expected_count', len(plan['pages'])):
        flags.append('output count differs from required slide count')
    if template_data:
        parts = template_parts(template_data)
        result['template'] = {'file': template_path, 'sha256': sha(Path(template_path).read_bytes()), **compare_parts(template_data, data, parts)}
        actual_parts = template_parts(data)
        result['template']['added_style_parts'] = sorted(actual_parts - parts)
        if any(result['template'][k] for k in ('missing', 'different', 'added_style_parts')):
            flags.append('master/layout/theme, linked assets or embedded font parts differ')
    for index, (expected, slide) in enumerate(zip(plan['pages'], actual['slides']), 1):
        layout = next((v for v in slide['links'].values() if '/slideLayouts/' in v), None)
        master = next((v for v in relations(data, layout).values() if '/slideMasters/' in v), None) if layout else None
        reference = template['layouts'].get(str(expected['layout'])) if template and 'layout' in expected else None
        if template and 'layout' in expected and (not reference or (layout, master) != (reference['path'], reference['master'])):
            flags.append(f'p{index}: wrong declared template layout or master')
        result['pages'].append({'page': index, 'layout': layout, 'master': master,
                                'expected_layout': reference['path'] if reference else None})
    locked = plan.get('immutable_pages', [])
    if locked and not plan.get('start'):
        flags.append('start file required for protected page comparison')
    elif locked:
        source = package(plan['start'])
        original = inventory(source)['slides']
        for old_page in locked:
            mapped = [i for i, row in enumerate(plan['pages'], 1)
                      if old_page in row.get('from_pages', [i] if plan.get('edits') else [])]
            if not 1 <= old_page <= len(original) or len(mapped) != 1 or mapped[0] > len(actual['slides']):
                flags.append(f'original p{old_page}: protected page needs one output mapping')
                continue
            start_part = original[old_page - 1]['path']
            output_part = actual['slides'][mapped[0] - 1]['path']
            parts = protected_parts(source, [start_part])
            comparison = compare_parts(source, data, parts)
            result['protected_pages'].append({'from_page': old_page, 'to_page': mapped[0], **comparison})
            if start_part != output_part or comparison['missing'] or comparison['different']:
                flags.append(f'original p{old_page}: protected page or its linked parts differ')
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('plan', type=Path)
    cli.add_argument('deck', type=Path)
    cli.add_argument('report', type=Path)
    args = cli.parse_args()
    result = compare(load(args.plan), args.deck)
    save(args.report, result)
    print(result['flags'])
    raise SystemExit(bool(result['flags']))
