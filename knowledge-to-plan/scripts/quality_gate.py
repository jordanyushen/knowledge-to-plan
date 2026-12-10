#!/usr/bin/env python3
"""Aggregate deterministic checks and independent R1-R4 reviews into a mandatory quality gate."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from check_concepts import check_concepts
from check_evidence import check_evidence
from compile_items import compile_plan, plan_sha256
from lint_pedagogy import lint_pedagogy
from make_review_packets import make_review_packets
from validate_plan import validate_plan


def _load_review_records(paths):
    records = []
    for path in paths:
        raw = Path(path).read_text(encoding='utf-8').strip()
        if not raw:
            continue
        if raw.startswith('{') and '\n' not in raw:
            records.append(json.loads(raw))
        elif raw.startswith('[') or (raw.startswith('{') and '"records"' in raw[:120]):
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                records.extend(parsed)
            elif isinstance(parsed, dict) and isinstance(parsed.get('records'), list):
                records.extend(parsed['records'])
            else:
                records.append(parsed)
        else:
            for line_no, line in enumerate(raw.splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except ValueError as exc:
                    raise ValueError(f'{path} 第 {line_no} 行 JSON 解析失败: {exc}') from exc
    return records


def _expected_answer_lookup(compiled):
    lookup = {}
    for lesson in compiled['lessons']:
        lid = lesson['id']
        for pool_name, is_threshold in (('questions', True), ('practice_pool', False)):
            prefix = '' if is_threshold else 'pool:'
            for q in lesson.get(pool_name, []) or []:
                qid = q['id']
                lookup[f'{lid}:{prefix}{qid}'] = {
                    'correct_index': q['correct_index'],
                    'options_count': len(q['options']),
                    'is_threshold': is_threshold,
                }
    return lookup


def evaluate_quality_gate(
    plan,
    review_records,
    packets_manifest=None,
    evidence=None,
    concepts=None,
    goal_map=None,
    pedagogy_review=None,
    author_model=None,
    strict=False,
    require_r4=False,
):
    """Evaluate all deterministic rules and isolated R1-R4 review records; return gate report."""
    open_issues = []
    warnings = []

    val_errors = validate_plan(plan)
    if val_errors:
        for msg in val_errors:
            open_issues.append({'code': 'structure_invalid', 'location': '$', 'message': msg})
        return {
            'schema_version': 1,
            'passed': False,
            'plan_sha256': plan_sha256(plan),
            'compiled_plan_sha256': None,
            'open_issues': open_issues,
            'warnings': warnings,
            'stats': {},
        }

    source_sha = plan_sha256(plan)
    compiled, compile_report = compile_plan(plan, evidence=evidence)
    compiled_sha = compile_report['compiled_plan_sha256']
    is_v2 = plan.get('schema_version') == 2
    strict_mode = bool(strict or is_v2)

    if packets_manifest is None:
        packets_manifest, _ = make_review_packets(plan, evidence=evidence)
    elif packets_manifest.get('source_plan_sha256') != source_sha:
        open_issues.append({
            'code': 'manifest_stale',
            'location': '$.packets_manifest',
            'message': '核验包 manifest.json 的 plan_sha256 与当前课程不一致',
        })

    lint = lint_pedagogy(plan, goal_map=goal_map, review=pedagogy_review, strict=strict_mode, concepts=concepts)
    lint_counts = Counter(issue['code'] for issue in lint['issues'])
    for issue in lint['issues']:
        if issue['severity'] == 'error' and not issue.get('reviewed', False):
            open_issues.append({
                'code': issue['code'],
                'location': issue['location'],
                'message': issue['message'],
            })
        elif issue['severity'] == 'warning' and not issue.get('reviewed', False):
            warnings.append({
                'code': issue['code'],
                'location': issue['location'],
                'message': issue['message'],
            })

    ev_report = None
    if evidence is not None:
        ev_report = check_evidence(evidence, plan=plan)
        if not ev_report['passed']:
            for err in ev_report['errors']:
                open_issues.append(err)
        warnings.extend(ev_report['warnings'])

    if concepts is not None:
        con_report = check_concepts(concepts, plan=plan, evidence=evidence)
        if not con_report['passed']:
            for err in con_report['errors']:
                open_issues.append(err)
        warnings.extend(con_report['warnings'])

    # Index answer key from compiled plan
    answers = _expected_answer_lookup(compiled)
    expected_r1 = set(packets_manifest.get('expected_ids', {}).get('r1_blind_solve', []))
    expected_r2 = set(packets_manifest.get('expected_ids', {}).get('r2_fact_check', []))
    expected_r3 = set(packets_manifest.get('expected_ids', {}).get('r3_taught_in_lesson', []))
    expected_r4 = set(packets_manifest.get('expected_ids', {}).get('r4_explanation_align', []))

    seen_r1 = defaultdict(list)
    seen_r2 = defaultdict(list)
    seen_r3 = defaultdict(list)
    seen_r4 = defaultdict(list)
    reviewer_models = set()

    for idx, rec in enumerate(review_records or []):
        if not isinstance(rec, dict):
            open_issues.append({'code': 'review_record_invalid', 'location': f'reviews[{idx}]', 'message': '核验记录必须是对象'})
            continue
        pid = rec.get('packet_id')
        if not isinstance(pid, str) or not pid.strip():
            open_issues.append({'code': 'review_record_invalid', 'location': f'reviews[{idx}]', 'message': '核验记录缺少 packet_id'})
            continue
        if rec.get('plan_sha256') != source_sha:
            open_issues.append({
                'code': 'review_record_stale',
                'location': pid,
                'message': f'核验记录 {pid} 绑定了过期的 plan_sha256',
            })
            continue
        rmodel = rec.get('reviewer_model')
        if isinstance(rmodel, str) and rmodel.strip():
            reviewer_models.add(rmodel.strip())
        if pid.startswith('R1:'):
            seen_r1[pid].append(rec)
        elif pid.startswith('R2:'):
            seen_r2[pid].append(rec)
        elif pid.startswith('R3:'):
            seen_r3[pid].append(rec)
        elif pid.startswith('R4:'):
            seen_r4[pid].append(rec)
        else:
            open_issues.append({'code': 'review_packet_unknown', 'location': pid, 'message': f'未知 packet_id 前缀: {pid}'})

    if author_model and reviewer_models and reviewer_models == {author_model}:
        warnings.append({
            'code': 'same_model_review',
            'location': '$.reviewers',
            'message': f'核验模型 ({author_model}) 与作者模型相同；建议至少为 R1/R2 更换独立模型。',
        })

    # Verify R1 blind solve
    r1_correct = 0
    for pid in sorted(expected_r1):
        recs = seen_r1.get(pid, [])
        if not recs:
            open_issues.append({'code': 'missing_r1_review', 'location': pid, 'message': f'缺少 R1 盲答核验记录: {pid}'})
            continue
        qkey = pid[3:]  # strip "R1:"
        expected = answers.get(qkey)
        selections = [r.get('selected_index') for r in recs]
        if len(set(selections)) > 1:
            open_issues.append({
                'code': 'r1_disagreement',
                'location': pid,
                'message': f'多名 R1 核验者对 {pid} 的选择不一致: {selections}',
            })
        all_ok = True
        for r in recs:
            if r.get('ambiguous') is True:
                all_ok = False
                open_issues.append({
                    'code': 'r1_ambiguous',
                    'location': pid,
                    'message': f'R1 核验者认为 {pid} 存在第二个可辩护答案',
                })
            elif expected and r.get('selected_index') != expected['correct_index']:
                all_ok = False
                open_issues.append({
                    'code': 'r1_answer_mismatch',
                    'location': pid,
                    'message': f'R1 盲答选 {r.get("selected_index")}，与课程正确项 {expected["correct_index"]} 不一致',
                })
        if all_ok:
            r1_correct += 1

    # Verify R2 fact check
    r2_supported = 0
    for pid in sorted(expected_r2):
        recs = seen_r2.get(pid, [])
        if not recs:
            open_issues.append({'code': 'missing_r2_review', 'location': pid, 'message': f'缺少 R2 事实核验记录: {pid}'})
            continue
        if all(r.get('verdict') == 'supported' for r in recs):
            r2_supported += 1
        else:
            bad = [r.get('verdict') for r in recs if r.get('verdict') != 'supported']
            open_issues.append({
                'code': 'r2_fact_unsupported',
                'location': pid,
                'message': f'R2 事实核验未通过 ({bad}): {pid}',
            })

    # Verify R3 taught-in-lesson
    r3_passed = 0
    for pid in sorted(expected_r3):
        recs = seen_r3.get(pid, [])
        if not recs:
            open_issues.append({'code': 'missing_r3_review', 'location': pid, 'message': f'缺少 R3 先教后考核验记录: {pid}'})
            continue
        qkey = pid[3:]  # strip "R3:"
        expected = answers.get(qkey)
        ok = True
        for r in recs:
            if r.get('answerable_from_text') is not True:
                ok = False
                open_issues.append({
                    'code': 'r3_not_answerable',
                    'location': pid,
                    'message': f'仅凭本课及之前正文无法解答 {pid}: {r.get("missing_concept", "")}',
                })
            elif expected and r.get('selected_index') != expected['correct_index']:
                ok = False
                open_issues.append({
                    'code': 'r3_answer_mismatch',
                    'location': pid,
                    'message': f'R3 仅凭正文答得 {r.get("selected_index")}，与课程正确项 {expected["correct_index"]} 不符',
                })
        if ok:
            r3_passed += 1

    # Verify R4 explanation alignment (mandatory when require_r4 or records supplied)
    r4_checked = 0
    if require_r4 or seen_r4:
        for pid in sorted(expected_r4):
            recs = seen_r4.get(pid, [])
            if not recs:
                if require_r4:
                    open_issues.append({'code': 'missing_r4_review', 'location': pid, 'message': f'缺少 R4 解析对齐核验记录: {pid}'})
                continue
            # pid format: R4:<lesson_id>:<qkey_tail>:o<idx>
            body_part, opt_part = pid[3:].rsplit(':o', 1)
            opt_idx = int(opt_part)
            expected = answers.get(body_part)
            is_correct_opt = expected is not None and opt_idx == expected['correct_index']
            expected_stance = 'supports_option' if is_correct_opt else 'refutes_option'
            ok = True
            for r in recs:
                if r.get('aligned') is not True or (r.get('stance') and r.get('stance') != expected_stance):
                    ok = False
                    open_issues.append({
                        'code': 'r4_explanation_misaligned',
                        'location': pid,
                        'message': f'R4 发现选项与解析错位或不自洽（期望立场 {expected_stance}，实际 {r.get("stance")}，aligned={r.get("aligned")}）',
                    })
            if ok:
                r4_checked += 1

    total_sections = sum(len(l['sections']) for l in plan['lessons'])
    sections_with_ev = sum(
        1 for l in plan['lessons'] for s in l['sections']
        if s.get('claims') or any('[[' in str(s.get(f, '')) for f in ('body', 'example'))
    )

    stats = {
        'r1_total': len(expected_r1),
        'r1_agreement_rate': round(r1_correct / len(expected_r1), 4) if expected_r1 else 1.0,
        'r2_total': len(expected_r2),
        'r2_supported_rate': round(r2_supported / len(expected_r2), 4) if expected_r2 else 1.0,
        'r3_total': len(expected_r3),
        'r3_pass_rate': round(r3_passed / len(expected_r3), 4) if expected_r3 else 1.0,
        'r4_checked': r4_checked,
        'evidence_coverage': round(sections_with_ev / total_sections, 4) if total_sections else 0.0,
        'lint_counts': dict(lint_counts),
        'open_issues_count': len(open_issues),
        'warnings_count': len(warnings),
    }

    return {
        'schema_version': 1,
        'passed': not open_issues,
        'plan_sha256': source_sha,
        'compiled_plan_sha256': compiled_sha,
        'author_model': author_model,
        'reviewer_models': sorted(reviewer_models),
        'stats': stats,
        'open_issues': open_issues,
        'warnings': warnings,
        'facts_verified': False,
        'note': 'Passed gate records isolated reviewer agreement and deterministic checks; never certifies absolute domain truth without human trial.',
    }


def main():
    parser = argparse.ArgumentParser(description='Run quality gate across deterministic rules and R1-R4 reviews.')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--packets-manifest', type=Path)
    parser.add_argument('--reviews', type=Path, nargs='+', required=True)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--concepts', type=Path)
    parser.add_argument('--goal-map', type=Path)
    parser.add_argument('--pedagogy-review', type=Path)
    parser.add_argument('--author-model')
    parser.add_argument('--strict', action='store_true')
    parser.add_argument('--require-r4', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        read_json = lambda p: json.loads(p.read_text(encoding='utf-8')) if p else None
        plan = read_json(args.plan)
        records = _load_review_records(args.reviews)
        report = evaluate_quality_gate(
            plan=plan,
            review_records=records,
            packets_manifest=read_json(args.packets_manifest),
            evidence=read_json(args.evidence),
            concepts=read_json(args.concepts),
            goal_map=read_json(args.goal_map),
            pedagogy_review=read_json(args.pedagogy_review),
            author_model=args.author_model,
            strict=args.strict,
            require_r4=args.require_r4,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        print(json.dumps({'passed': report['passed'], 'stats': report['stats'], 'output': str(args.output)}, ensure_ascii=False))
        return 0 if report['passed'] else 2
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
