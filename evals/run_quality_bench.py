#!/usr/bin/env python3
"""Run deterministic quality checks across negative and positive benchmark courses."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(REPO_ROOT / 'knowledge-to-plan' / 'scripts'))

from check_concepts import check_concepts, derive_goal_map
from check_evidence import check_evidence
from compile_items import compile_plan
from lint_pedagogy import lint_pedagogy
from validate_plan import validate_plan


def _load(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def evaluate_case(case_dir):
    plan = _load(case_dir / 'plan.json')
    evidence = _load(case_dir / 'evidence.json')
    concepts = _load(case_dir / 'concepts.json')
    estimate = _load(case_dir / 'estimate.json')
    expected = _load(case_dir / 'expected-findings.json') or {}
    strict = bool(expected.get('strict', plan.get('schema_version') == 2))

    counts = Counter()
    blocking_errors = []

    val_errors = validate_plan(plan)
    if val_errors:
        counts['structure_invalid'] += len(val_errors)
        blocking_errors.extend(val_errors)

    goal_map = None
    if concepts is not None and not val_errors:
        goal_map = derive_goal_map(concepts, plan, estimate)

    lint = lint_pedagogy(plan, goal_map=goal_map, strict=strict, concepts=concepts)
    for issue in lint['issues']:
        counts[issue['code']] += 1
        if issue['severity'] == 'error' and not issue.get('reviewed', False):
            blocking_errors.append(f"{issue['code']}: {issue['message']}")

    if evidence is not None:
        ev = check_evidence(evidence, plan=plan, sources_root=REPO_ROOT)
        for err in ev['errors']:
            counts[err['code']] += 1
            blocking_errors.append(f"{err['code']}: {err['message']}")

    if concepts is not None:
        con = check_concepts(concepts, plan=plan, evidence=evidence)
        for err in con['errors']:
            counts[err['code']] += 1
            blocking_errors.append(f"{err['code']}: {err['message']}")

    if not val_errors:
        compile_plan(plan, evidence=evidence)

    return counts, blocking_errors


def run_bench(bench_root=ROOT / 'quality-bench'):
    neg_results = []
    pos_results = []
    failures = []

    for case_dir in sorted((bench_root / 'negative').iterdir()):
        if not case_dir.is_dir():
            continue
        expected = _load(case_dir / 'expected-findings.json')
        counts, _ = evaluate_case(case_dir)
        exp_codes = expected.get('expected_codes', [])
        missing = [code for code in exp_codes if counts[code] == 0]
        below_min = [
            f'{code}({counts[code]}<{minimum})'
            for code, minimum in (expected.get('min_counts') or {}).items()
            if counts[code] < minimum
        ]
        ok = not missing and not below_min
        if not ok:
            failures.append(f'negative/{case_dir.name}: missing={missing}, below_min={below_min}')
        neg_results.append({
            'case': case_dir.name,
            'passed': ok,
            'expected_codes': exp_codes,
            'missing': missing,
            'below_min': below_min,
            'counts': dict(counts),
        })

    for case_dir in sorted((bench_root / 'positive').iterdir()):
        if not case_dir.is_dir():
            continue
        counts, errors = evaluate_case(case_dir)
        ok = not errors
        if not ok:
            failures.append(f'positive/{case_dir.name}: unexpected blocking errors={errors}')
        pos_results.append({
            'case': case_dir.name,
            'passed': ok,
            'blocking_errors': errors,
            'counts': dict(counts),
        })

    total_neg = len(neg_results)
    caught_neg = sum(1 for r in neg_results if r['passed'])
    return {
        'passed': not failures,
        'negative_recall': f'{caught_neg}/{total_neg}',
        'positive_clean': f'{sum(1 for r in pos_results if r["passed"])}/{len(pos_results)}',
        'negative': neg_results,
        'positive': pos_results,
        'failures': failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bench', type=Path, default=ROOT / 'quality-bench')
    args = parser.parse_args()
    report = run_bench(args.bench)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] else 2


if __name__ == '__main__':
    sys.exit(main())
