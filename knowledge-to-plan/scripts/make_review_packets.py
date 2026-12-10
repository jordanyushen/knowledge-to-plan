#!/usr/bin/env python3
"""Generate isolated R1-R4 review packet JSONL files without leaking answer keys."""

import argparse
import json
from pathlib import Path
import re
import sys

from compile_items import compile_plan, plan_sha256
from validate_plan import load_validated

INLINE_EV_RE = re.compile(r'\[\[([A-Za-z0-9_.-]+)\]\]')


def _write_jsonl(path, records):
    lines = [json.dumps(r, ensure_ascii=False, allow_nan=False) for r in records]
    path.write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')


def _lesson_context_text(lessons, up_to_day):
    blocks = []
    for lesson in lessons:
        if lesson['day'] > up_to_day:
            continue
        sec_texts = []
        for idx, sec in enumerate(lesson['sections']):
            part = f"[第{lesson['day']}课 第{idx + 1}节：{sec['title']}]\n{sec['body']}"
            if sec.get('example'):
                part += f"\n例题：{sec['example']}"
            sec_texts.append(part)
        takeaways = '；'.join(lesson.get('takeaways', []))
        blocks.append('\n'.join(sec_texts) + (f'\n要点：{takeaways}' if takeaways else ''))
    return '\n\n'.join(blocks)


def make_review_packets(plan, evidence=None):
    """Build isolated packet lists for R1 (blind solve), R2 (fact check), R3 (taught-in-lesson), R4 (explanation alignment)."""
    source_sha = plan_sha256(plan)
    compiled, compile_report = compile_plan(plan, evidence=evidence)
    compiled_sha = compile_report['compiled_plan_sha256']

    cards_by_id = {}
    if isinstance(evidence, dict):
        for card in evidence.get('cards', []) or []:
            if isinstance(card, dict) and card.get('id'):
                cards_by_id[card['id']] = card

    r1_packets = []
    r2_packets = []
    r3_packets = []
    r4_packets = []

    raw_lessons = plan['lessons']
    comp_lessons = compiled['lessons']

    for li, (raw_lesson, comp_lesson) in enumerate(zip(raw_lessons, comp_lessons)):
        lid = comp_lesson['id']
        day = comp_lesson['day']
        context_text = _lesson_context_text(comp_lessons, day)

        # R2 packets for section claims & inline evidence citations
        for si, raw_sec in enumerate(raw_lesson['sections']):
            cited = []
            for ci, claim in enumerate(raw_sec.get('claims', []) or []):
                if not isinstance(claim, dict) or claim.get('illustrative'):
                    continue
                ev_list = [cards_by_id[eid] for eid in claim.get('evidence', []) if eid in cards_by_id]
                r2_packets.append({
                    'packet_id': f'R2:{lid}:s{si}:c{ci}',
                    'kind': 'r2_fact_check',
                    'plan_sha256': source_sha,
                    'compiled_sha256': compiled_sha,
                    'location': f'$.lessons[{li}].sections[{si}].claims[{ci}]',
                    'statement': claim['text'],
                    'evidence': [{'id': c['id'], 'locator': c.get('locator', ''), 'quote': c.get('quote', '')} for c in ev_list],
                })
            for field in ('body', 'example'):
                val = raw_sec.get(field)
                if isinstance(val, str):
                    for match in INLINE_EV_RE.finditer(val):
                        eid = match.group(1)
                        if eid not in cited and eid in cards_by_id:
                            cited.append(eid)
                            card = cards_by_id[eid]
                            r2_packets.append({
                                'packet_id': f'R2:{lid}:s{si}:ev:{eid}',
                                'kind': 'r2_fact_check',
                                'plan_sha256': source_sha,
                                'compiled_sha256': compiled_sha,
                                'location': f'$.lessons[{li}].sections[{si}].{field}',
                                'statement': card.get('claim', ''),
                                'evidence': [{'id': card['id'], 'locator': card.get('locator', ''), 'quote': card.get('quote', '')}],
                            })

        # R1, R3, R4 packets for questions (and R1/R4 for practice_pool)
        for pool_name, is_threshold in (('questions', True), ('practice_pool', False)):
            for qi, q in enumerate(comp_lesson.get(pool_name, []) or []):
                qid = q['id']
                prefix = '' if is_threshold else 'pool:'
                # R1: strictly question prompt + shuffled options ONLY (no answer, no explanations)
                r1_packets.append({
                    'packet_id': f'R1:{lid}:{prefix}{qid}',
                    'kind': 'r1_blind_solve',
                    'plan_sha256': source_sha,
                    'compiled_sha256': compiled_sha,
                    'lesson_id': lid,
                    'day': day,
                    'question_id': qid,
                    'is_threshold': is_threshold,
                    'prompt': q['prompt'],
                    'options': list(q['options']),
                })
                if is_threshold:
                    # R3: prompt + options + ONLY lessons 1..day text (no answer)
                    r3_packets.append({
                        'packet_id': f'R3:{lid}:{qid}',
                        'kind': 'r3_taught_in_lesson',
                        'plan_sha256': source_sha,
                        'compiled_sha256': compiled_sha,
                        'lesson_id': lid,
                        'day': day,
                        'question_id': qid,
                        'prompt': q['prompt'],
                        'options': list(q['options']),
                        'context_text': context_text,
                    })
                # R4: per-option alignment check without revealing which option is marked correct
                for oi, (opt, exp) in enumerate(zip(q['options'], q['explanations'])):
                    r4_packets.append({
                        'packet_id': f'R4:{lid}:{prefix}{qid}:o{oi}',
                        'kind': 'r4_explanation_align',
                        'plan_sha256': source_sha,
                        'compiled_sha256': compiled_sha,
                        'lesson_id': lid,
                        'question_id': qid,
                        'option_index': oi,
                        'prompt': q['prompt'],
                        'option': opt,
                        'explanation': exp,
                    })

        # If no explicit R2 claims exist for a lesson, still generate an R2 packet for lesson takeaways if evidence is present.
        if not any(p['location'].startswith(f'$.lessons[{li}].') for p in r2_packets) and cards_by_id:
            lesson_cards = [c for c in cards_by_id.values() if c.get('source_id') in raw_lesson.get('source_ids', [])]
            if lesson_cards:
                r2_packets.append({
                    'packet_id': f'R2:{lid}:takeaways',
                    'kind': 'r2_fact_check',
                    'plan_sha256': source_sha,
                    'compiled_sha256': compiled_sha,
                    'location': f'$.lessons[{li}].takeaways',
                    'statement': '；'.join(raw_lesson.get('takeaways', [])),
                    'evidence': [{'id': c['id'], 'locator': c.get('locator', ''), 'quote': c.get('quote', '')} for c in lesson_cards[:5]],
                })

    manifest = {
        'schema_version': 1,
        'source_plan_sha256': source_sha,
        'compiled_plan_sha256': compiled_sha,
        'files': {
            'r1_blind_solve': 'r1_blind_solve.jsonl',
            'r2_fact_check': 'r2_fact_check.jsonl',
            'r3_taught_in_lesson': 'r3_taught_in_lesson.jsonl',
            'r4_explanation_align': 'r4_explanation_align.jsonl',
        },
        'counts': {
            'r1_blind_solve': len(r1_packets),
            'r2_fact_check': len(r2_packets),
            'r3_taught_in_lesson': len(r3_packets),
            'r4_explanation_align': len(r4_packets),
        },
        'expected_ids': {
            'r1_blind_solve': [p['packet_id'] for p in r1_packets],
            'r2_fact_check': [p['packet_id'] for p in r2_packets],
            'r3_taught_in_lesson': [p['packet_id'] for p in r3_packets],
            'r4_explanation_align': [p['packet_id'] for p in r4_packets],
        },
    }
    return manifest, {
        'r1_blind_solve.jsonl': r1_packets,
        'r2_fact_check.jsonl': r2_packets,
        'r3_taught_in_lesson.jsonl': r3_packets,
        'r4_explanation_align.jsonl': r4_packets,
    }


def write_review_packets(plan, output_dir, evidence=None, overwrite=False):
    output = Path(output_dir).resolve()
    manifest, files = make_review_packets(plan, evidence=evidence)
    targets = [output / 'manifest.json'] + [output / name for name in files]
    if not overwrite and any(t.exists() for t in targets):
        raise ValueError(f'核验包输出目录已存在文件，请先检查或使用 --overwrite: {output}')
    output.mkdir(parents=True, exist_ok=True)
    for name, records in files.items():
        _write_jsonl(output / name, records)
    (output / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8',
    )
    return manifest


def main():
    parser = argparse.ArgumentParser(description='Generate isolated review packets for R1-R4.')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    try:
        plan = load_validated(args.plan)
        evidence = json.loads(args.evidence.read_text(encoding='utf-8')) if args.evidence else None
        manifest = write_review_packets(plan, args.output, evidence=evidence, overwrite=args.overwrite)
        print(json.dumps({'generated': True, 'output': str(args.output.resolve()), 'counts': manifest['counts']}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'generated': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
