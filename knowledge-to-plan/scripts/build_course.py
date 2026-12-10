#!/usr/bin/env python3
"""Complete-course delivery gate: budget evidence, goal coverage and quality risks.

The low-level build_learning_site remains available for legacy plans and drafts.
Neither entrypoint can certify teaching facts or genuine learner mastery.
"""
import argparse
import json
from pathlib import Path
import sys

from budget_evidence import check_budget_record, load_json
from build_learning_site import build
from check_concepts import check_concepts
from check_evidence import check_evidence
from lint_pedagogy import lint_pedagogy, plan_sha256
from validate_plan import validate_plan


def build_course(plan, estimate, budget, goal_map, output, expected_days,
                 expected_daily_minutes, review=None, calendar=False, overwrite=False,
                 quality_gate=None, draft=False, evidence=None, concepts=None,
                 author_model=None, require_quality_gate=False, outlook_ics=False):
    errors = validate_plan(plan, expected_days, expected_daily_minutes)
    if errors:
        raise ValueError('\n'.join(errors))
    plan_digest = plan_sha256(plan)
    is_v2 = plan.get('schema_version') == 2
    must_gate = bool(require_quality_gate or is_v2)

    if draft and quality_gate is not None:
        raise ValueError('--draft and --quality-gate cannot be combined; deliver either a verified build or an explicit draft')
    if must_gate and not draft and quality_gate is None:
        raise ValueError('quality gate required: provide --quality-gate /path/quality-gate.json or pass --draft explicitly')

    if quality_gate is not None:
        if not isinstance(quality_gate, dict) or quality_gate.get('plan_sha256') != plan_digest:
            raise ValueError('quality-gate.json is stale or bound to a different plan')
        if quality_gate.get('passed') is not True or quality_gate.get('open_issues'):
            raise ValueError('quality-gate.json has open issues and blocked course delivery')

    checked_budget = check_budget_record(plan, estimate, budget, expected_days, expected_daily_minutes)
    if not isinstance(goal_map, dict) or not isinstance(goal_map.get('goals'), list):
        raise ValueError('goal-map.json is required for complete-course delivery')
    mapped = {g.get('id'): g.get('description') for g in goal_map['goals'] if isinstance(g, dict)}
    estimated = {g['id']: g['outcome'] for g in estimate['goals']}
    if mapped != estimated or len(mapped) != len(goal_map['goals']):
        raise ValueError('goal-map goals must match every estimated outcome exactly without duplicates')

    if evidence is not None:
        ev_report = check_evidence(evidence, plan=plan)
        if not ev_report['passed']:
            raise ValueError('evidence check blocked delivery:\n' + '\n'.join(
                f"{e['code']} at {e['location']}: {e['message']}" for e in ev_report['errors']))
    if concepts is not None:
        con_report = check_concepts(concepts, plan=plan, evidence=evidence)
        if not con_report['passed']:
            raise ValueError('concepts check blocked delivery:\n' + '\n'.join(
                f"{e['code']} at {e['location']}: {e['message']}" for e in con_report['errors']))

    quality = lint_pedagogy(plan, goal_map=goal_map, review=review, strict=is_v2, concepts=concepts)
    if not quality['passed']:
        blockers = [i for i in quality['issues'] if i['severity'] == 'error' and not i.get('resolved', False)]
        raise ValueError('teaching quality gate blocked delivery:\n' + '\n'.join(
            i['code'] + ' at ' + i['location'] + ': ' + i['message'] for i in blockers))
    output = Path(output).resolve()
    artifacts = {'estimate.json': estimate, 'budget.json': budget,
                 'goal-map.json': goal_map, 'pedagogy-report.json': quality}
    if review is not None:
        artifacts['review.json'] = review
    if quality_gate is not None:
        artifacts['quality-gate.json'] = quality_gate
    if evidence is not None:
        artifacts['evidence.json'] = evidence
    if concepts is not None:
        artifacts['concepts.json'] = concepts

    names = set(artifacts) | {'index.html', 'plan.json', 'delivery-report.json'}
    if is_v2:
        names.add('compiled-plan.json')
    if calendar:
        names.add('schedule.ics')
    if outlook_ics:
        names.add('outlook-schedule.ics')
    if not overwrite and any((output / name).exists() for name in names):
        raise ValueError('delivery output already exists; inspect it before using --overwrite')

    if draft:
        delivery_status = 'draft'
        content_review_status = 'draft_unverified'
    elif quality_gate is not None:
        delivery_status = 'quality_gated'
        content_review_status = 'quality_gate_passed'
    else:
        delivery_status = 'generated_pending_content_review'
        content_review_status = quality['content_review_status']

    report = {
        'delivery_status': delivery_status,
        'course_structure_complete': True,
        'plan_sha256': checked_budget['plan_sha256'],
        'scope': estimate['scope'], 'selected_goal': estimate['selected_goal'],
        'budget_status': checked_budget['status'], 'budget_arithmetic_verified': True,
        'structure_valid': True, 'pedagogy_checks_passed': True,
        'content_review_status': content_review_status,
        'facts_verified': False, 'time_feasibility': 'estimated',
        'learner_trial': 'not_recorded',
        'author_model': author_model or (quality_gate.get('author_model') if quality_gate else None),
        'reviewer_models': quality_gate.get('reviewer_models', []) if quality_gate else [],
        'quality_gate_stats': quality_gate.get('stats') if quality_gate else None,
        'note': 'Author-supplied coverage and quality checks passed. Semantic content completeness, facts and task times still require scoped review.'
    }
    artifacts['delivery-report.json'] = report
    # Reject malformed/NaN author metadata before creating any usable course.
    # Goal maps and finding records are evidence shape, not proof of completeness.
    serialized = {name: json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
                  for name, value in artifacts.items()}
    result = build(plan, output, calendar=calendar, overwrite=overwrite,
                   expected_days=expected_days, expected_daily_minutes=expected_daily_minutes,
                   evidence=evidence, draft=draft, outlook_ics=outlook_ics)
    for name, value in serialized.items():
        (output / name).write_text(value, encoding='utf-8')
    return {**result, **report, 'report': str(output / 'delivery-report.json')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'estimate', 'budget', 'goal-map', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--review', type=Path, help='Exact-plan content findings and per-issue resolutions')
    parser.add_argument('--quality-gate', type=Path, help='Required quality gate report from quality_gate.py (unless --draft)')
    parser.add_argument('--draft', action='store_true', help='Explicitly mark course as unverified draft and show banner')
    parser.add_argument('--evidence', type=Path, help='Evidence cards JSON')
    parser.add_argument('--concepts', type=Path, help='Concept dependency graph JSON')
    parser.add_argument('--author-model', help='Authoring model name for provenance')
    parser.add_argument('--expected-days', type=int, required=True)
    parser.add_argument('--expected-daily-minutes', type=int, required=True)
    parser.add_argument('--calendar', action='store_true')
    parser.add_argument('--outlook-ics', action='store_true', help='Optional: export Outlook-compatible outlook-schedule.ics')
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    try:
        result = build_course(
            load_json(args.plan), load_json(args.estimate), load_json(args.budget),
            load_json(args.goal_map), args.output, args.expected_days,
            args.expected_daily_minutes, load_json(args.review) if args.review else None,
            args.calendar, args.overwrite,
            quality_gate=load_json(args.quality_gate) if args.quality_gate else None,
            draft=args.draft,
            evidence=load_json(args.evidence) if args.evidence else None,
            concepts=load_json(args.concepts) if args.concepts else None,
            author_model=args.author_model,
            require_quality_gate=True,
            outlook_ics=args.outlook_ics,
        )
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        print(json.dumps({'delivered': False, 'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({'delivered': True, **result}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
