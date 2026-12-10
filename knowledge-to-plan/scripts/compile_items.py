#!/usr/bin/env python3
"""Compile schema_version 2 authoring plans into shuffled, computed runtime plans."""

import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import re
import sys

from safe_calc import eval_expr, format_numeric, round_numeric
from validate_plan import load_validated, validate_plan

INLINE_EV_RE = re.compile(r'\[\[([A-Za-z0-9_.-]+)\]\]')


def plan_sha256(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _deterministic_order(seed_prefix, items):
    scored = []
    for idx, item in enumerate(items):
        digest = hashlib.sha256(f'{seed_prefix}|{idx}|{item["text"]}'.encode('utf-8')).hexdigest()
        scored.append((digest, idx, item))
    scored.sort(key=lambda row: (row[0], row[1]))
    return [row[2] for row in scored]


def _longest_run(seq):
    if not seq:
        return 0
    best = cur = 1
    for prev, curr in zip(seq, seq[1:]):
        cur = cur + 1 if curr == prev else 1
        if cur > best:
            best = cur
    return best


def _build_unshuffled_choices(q):
    qtype = q.get('type', 'single')
    choices = []
    if qtype == 'single':
        ans = q['answer']
        choices.append({
            'text': ans['text'],
            'why': ans['why'],
            'is_correct': True,
            'misconception': None,
        })
        for d in q['distractors']:
            choices.append({
                'text': d['text'],
                'why': d['why'],
                'is_correct': False,
                'misconception': d['misconception'],
            })
        return choices

    params = q.get('params', {})
    unit = q.get('unit', '')
    digits = q.get('round', 2)
    ans = q['answer']
    ans_val = round_numeric(eval_expr(ans['expr'], params), digits)
    ans_text = format_numeric(ans_val, digits, unit)
    choices.append({
        'text': ans_text,
        'why': ans['why'].replace('{{result}}', ans_text),
        'is_correct': True,
        'misconception': None,
        'numeric_value': ans_val,
    })
    for d in q['distractors']:
        d_val = round_numeric(eval_expr(d['expr'], params), digits)
        d_text = format_numeric(d_val, digits, unit)
        choices.append({
            'text': d_text,
            'why': d['why'].replace('{{result}}', d_text),
            'is_correct': False,
            'misconception': d['misconception'],
            'numeric_value': d_val,
        })
    return choices


def _compile_question(q, course_id, lesson_id, salt):
    unshuffled = _build_unshuffled_choices(q)
    seed_prefix = f'{course_id}|{lesson_id}|{q["id"]}|{salt}'
    ordered = _deterministic_order(seed_prefix, unshuffled)
    correct_indices = [i for i, item in enumerate(ordered) if item['is_correct']]
    assert len(correct_indices) == 1
    out = {
        'id': q['id'],
        'prompt': q['prompt'],
        'options': [item['text'] for item in ordered],
        'correct_index': correct_indices[0],
        'explanations': [item['why'] for item in ordered],
    }
    for meta_key in ('type', 'level', 'concepts', 'taught_in'):
        if meta_key in q:
            out[meta_key] = copy.deepcopy(q[meta_key])
    out['misconceptions'] = [item['misconception'] for item in ordered]
    return out


def _distribution_score(compiled_lessons):
    """Return (violation_count, max_ratio, max_run) across threshold questions grouped by arity."""
    by_arity = {}
    for lesson in compiled_lessons:
        for q in lesson['questions']:
            by_arity.setdefault(len(q['options']), []).append(q['correct_index'])
    violations = 0
    worst_ratio = 0.0
    worst_run = 0
    for arity, answers in by_arity.items():
        total = len(answers)
        counts = Counter(answers)
        ratio = max(counts.values()) / total
        run = _longest_run(answers)
        worst_ratio = max(worst_ratio, ratio)
        worst_run = max(worst_run, run)
        if total >= 5 and ratio > 0.40:
            violations += 1
        elif total == 4 and len(counts) < min(arity, 2):
            violations += 1
        if total >= 4 and run >= 4:
            violations += 1
    return violations, worst_ratio, worst_run


def _strip_and_attach_evidence(section, cards_by_id):
    cited_ids = []
    for field in ('body', 'example'):
        val = section.get(field)
        if isinstance(val, str):
            for match in INLINE_EV_RE.finditer(val):
                ev_id = match.group(1)
                if ev_id not in cited_ids:
                    cited_ids.append(ev_id)
            section[field] = INLINE_EV_RE.sub('', val).strip()
    for claim in section.get('claims', []) or []:
        if isinstance(claim, dict):
            for ev_id in claim.get('evidence', []) or []:
                if ev_id not in cited_ids:
                    cited_ids.append(ev_id)
    if cited_ids and cards_by_id:
        notes = []
        for ev_id in cited_ids:
            card = cards_by_id.get(ev_id)
            if card:
                notes.append({
                    'id': ev_id,
                    'source_id': card.get('source_id', ''),
                    'locator': card.get('locator', ''),
                    'quote': card.get('quote', ''),
                    'claim': card.get('claim', ''),
                    'illustrative': bool(card.get('illustrative', False)),
                })
        if notes:
            section['evidence_notes'] = notes


def compile_plan(plan, evidence=None, max_salt_tries=64):
    """Compile a validated plan (v1 or v2) into a deterministic runtime plan plus compile report."""
    errors = validate_plan(plan)
    if errors:
        raise ValueError('\n'.join(errors))

    source_sha = plan_sha256(plan)
    version = plan.get('schema_version', 1)
    cards_by_id = {}
    if isinstance(evidence, dict):
        for card in evidence.get('cards', []) or []:
            if isinstance(card, dict) and card.get('id'):
                cards_by_id[card['id']] = card

    has_v2_items = (
        version == 2
        or any(
            'practice_pool' in l
            or 'review_pull' in l
            or (isinstance(l.get('practice'), dict) and ('answer_expr' in l['practice'] or 'solution_steps' in l['practice']))
            for l in plan['lessons']
        )
    )

    if version == 1 and not has_v2_items and not cards_by_id:
        compiled = copy.deepcopy(plan)
        return compiled, {
            'compiled': False,
            'schema_version': 1,
            'source_plan_sha256': source_sha,
            'compiled_plan_sha256': source_sha,
            'shuffle_salt': None,
        }

    course_id = plan['course']['id']
    compiled = copy.deepcopy(plan)
    compiled['schema_version'] = 1

    # Strip inline evidence markers and compile structured practice.
    for lesson in compiled['lessons']:
        for section in lesson['sections']:
            _strip_and_attach_evidence(section, cards_by_id)
        if isinstance(lesson.get('practice'), dict):
            pr = dict(lesson['practice'])
            if 'answer_expr' in pr:
                digits = pr.get('round', 2)
                unit = pr.get('unit', '')
                val = round_numeric(eval_expr(pr['answer_expr'], pr.get('params', {})), digits)
                pr['computed_answer'] = format_numeric(val, digits, unit)
            lesson['practice'] = pr

    if version == 1:
        # Preserve v1 question indices when already authored in v1.
        report = {
            'compiled': True,
            'source_schema_version': 1,
            'source_plan_sha256': source_sha,
            'compiled_plan_sha256': plan_sha256(compiled),
            'shuffle_salt': None,
        }
        return compiled, report

    # Search for best shuffle salt for v2 plans.
    best_candidate = None
    best_score = None
    best_salt = 0
    for salt in range(max_salt_tries):
        candidate_lessons = copy.deepcopy(compiled['lessons'])
        for orig_lesson, out_lesson in zip(plan['lessons'], candidate_lessons):
            lid = orig_lesson['id']
            out_lesson['questions'] = [
                _compile_question(q, course_id, lid, salt)
                for q in orig_lesson['questions']
            ]
            if 'practice_pool' in orig_lesson:
                out_lesson['practice_pool'] = [
                    _compile_question(q, course_id, lid, salt)
                    for q in orig_lesson['practice_pool']
                ]
        score = _distribution_score(candidate_lessons)
        if best_score is None or score < best_score:
            best_score = score
            best_candidate = candidate_lessons
            best_salt = salt
        if score[0] == 0:
            break

    compiled['lessons'] = best_candidate
    meta = dict(compiled.get('meta') or {})
    meta.update({
        'compiled_from_schema': 2,
        'source_plan_sha256': source_sha,
        'shuffle_salt': best_salt,
    })
    compiled['meta'] = meta

    by_arity = {}
    for l in compiled['lessons']:
        for q in l['questions']:
            by_arity.setdefault(len(q['options']), Counter())[q['correct_index']] += 1
    distribution = {str(arity): {str(k): v for k, v in sorted(cnt.items())} for arity, cnt in sorted(by_arity.items())}

    report = {
        'compiled': True,
        'source_schema_version': 2,
        'source_plan_sha256': source_sha,
        'compiled_plan_sha256': plan_sha256(compiled),
        'shuffle_salt': best_salt,
        'answer_distribution': distribution,
        'distribution_violations': best_score[0],
        'max_position_ratio': round(best_score[1], 4),
        'max_consecutive_run': best_score[2],
    }
    return compiled, report


def main():
    parser = argparse.ArgumentParser(description='Compile v2 plan into shuffled runtime plan.')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    try:
        plan = load_validated(args.plan)
        evidence = json.loads(args.evidence.read_text(encoding='utf-8')) if args.evidence else None
        compiled, report = compile_plan(plan, evidence=evidence)
        for p in [args.output] + ([args.report] if args.report else []):
            if p.exists() and not args.overwrite:
                raise ValueError(f'输出已存在，请先检查或使用 --overwrite: {p}')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(compiled, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'compiled': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
