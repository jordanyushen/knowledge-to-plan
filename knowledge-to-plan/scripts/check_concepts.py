#!/usr/bin/env python3
"""Validate concept dependency graph, prerequisite ordering, and goal-map derivation."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


def plan_sha256(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _has_cycle(graph):
    state = {}

    def dfs(node):
        st = state.get(node, 0)
        if st == 1:
            return True
        if st == 2:
            return False
        state[node] = 1
        for dep in graph.get(node, []):
            if dfs(dep):
                return True
        state[node] = 2
        return False

    return any(dfs(node) for node in graph)


def check_concepts(concepts_doc, plan=None, evidence=None):
    errors = []
    warnings = []
    if not isinstance(concepts_doc, dict) or not isinstance(concepts_doc.get('concepts'), list) or not concepts_doc['concepts']:
        return {'passed': False, 'errors': [{'code': 'concepts_invalid', 'location': '$.concepts', 'message': 'concepts 必须是非空数组'}], 'warnings': [], 'terms_by_concept': {}}

    by_id = {}
    graph = {}
    terms_by_concept = {}
    ev_ids = {c['id'] for c in (evidence.get('cards', []) if isinstance(evidence, dict) else []) if isinstance(c, dict) and _text(c.get('id'))}

    for idx, item in enumerate(concepts_doc['concepts']):
        loc = f'$.concepts[{idx}]'
        if not isinstance(item, dict) or not _text(item.get('id')) or not _text(item.get('name')):
            errors.append({'code': 'concept_invalid', 'location': loc, 'message': '概念缺少 id 或 name'})
            continue
        cid = item['id']
        if cid in by_id:
            errors.append({'code': 'concept_duplicate', 'location': loc + '.id', 'message': f'概念 id 重复: {cid}'})
            continue
        by_id[cid] = item
        terms = item.get('terms', [])
        if not isinstance(terms, list) or not terms or not all(_text(t) for t in terms):
            errors.append({'code': 'concept_terms_missing', 'location': loc + '.terms', 'message': f'概念 {cid} 必须提供非空 terms 术语数组'})
            terms_by_concept[cid] = []
        else:
            terms_by_concept[cid] = [t.strip() for t in terms]
        prereq = item.get('prereq', [])
        if not isinstance(prereq, list) or any(not _text(p) for p in prereq):
            errors.append({'code': 'concept_prereq_invalid', 'location': loc + '.prereq', 'message': f'概念 {cid} 的 prereq 必须为字符串数组'})
            graph[cid] = []
        else:
            graph[cid] = list(prereq)
        if evidence is not None:
            for ev in item.get('evidence', []) or []:
                if ev not in ev_ids:
                    errors.append({'code': 'concept_evidence_unknown', 'location': loc + '.evidence', 'message': f'概念 {cid} 引用了未知证据 {ev}'})

    for cid, deps in graph.items():
        for dep in deps:
            if dep not in by_id:
                errors.append({'code': 'concept_prereq_unknown', 'location': '$.concepts', 'message': f'概念 {cid} 的先修 {dep} 不存在'})

    if not errors and _has_cycle(graph):
        errors.append({'code': 'concept_cycle', 'location': '$.concepts', 'message': '概念先修图存在循环依赖'})

    if plan is not None and isinstance(plan.get('lessons'), list):
        taught_first_day = {}
        tested_days = {}
        reviewed_days = {}
        for lesson in plan['lessons']:
            day = lesson.get('day', 0)
            lesson_concepts = set(lesson.get('concepts', []) or [])
            for q in lesson.get('questions', []) or []:
                for cid in q.get('concepts', []) or []:
                    if cid not in by_id:
                        errors.append({'code': 'unknown_question_concept', 'location': f'day {day} {q.get("id")}', 'message': f'题目引用了未定义概念 {cid}'})
                    else:
                        tested_days.setdefault(cid, []).append(day)
                taught = q.get('taught_in')
                if isinstance(taught, dict):
                    t_lid = taught.get('lesson')
                    t_lesson = next((l for l in plan['lessons'] if l.get('id') == t_lid), None)
                    if t_lesson is not None:
                        for cid in q.get('concepts', []) or []:
                            t_day = t_lesson['day']
                            if cid not in taught_first_day or t_day < taught_first_day[cid]:
                                taught_first_day[cid] = t_day
            for cid in lesson_concepts:
                if cid not in by_id:
                    errors.append({'code': 'unknown_lesson_concept', 'location': f'day {day}', 'message': f'课程引用了未定义概念 {cid}'})
                elif cid not in taught_first_day or day < taught_first_day[cid]:
                    taught_first_day[cid] = day
            if lesson.get('review_of'):
                for r_day in lesson['review_of']:
                    for cid, fday in list(taught_first_day.items()):
                        if fday == r_day:
                            reviewed_days.setdefault(cid, []).append(day)

        for cid, item in by_id.items():
            for dep in item.get('prereq', []) or []:
                if cid in taught_first_day and dep in taught_first_day:
                    if taught_first_day[cid] < taught_first_day[dep]:
                        errors.append({
                            'code': 'prereq_order_violation',
                            'location': '$.lessons',
                            'message': f'概念 {cid}(第{taught_first_day[cid]}课) 安排在先修概念 {dep}(第{taught_first_day[dep]}课) 之前',
                        })
            if item.get('core', True) and cid not in tested_days:
                warnings.append({'code': 'core_concept_untested', 'location': '$.concepts', 'message': f'核心概念 {cid} 没有绑定测验题'})

    return {
        'passed': not errors,
        'errors': errors,
        'warnings': warnings,
        'terms_by_concept': terms_by_concept,
    }


def derive_goal_map(concepts_doc, plan, estimate=None):
    """Derive a goal-map.json compatible dict from concepts.json, plan.json, and optional estimate.json."""
    by_day = {l['day']: l for l in plan['lessons']}
    by_id = {l['id']: l for l in plan['lessons']}
    concept_to_goal = {}
    if estimate and isinstance(estimate.get('goals'), list):
        # If concepts carry goal_id, group by goal_id; otherwise map concepts 1-to-1 or match estimate ids.
        est_ids = {g['id']: g['outcome'] for g in estimate['goals']}
    else:
        est_ids = {}

    grouped = {}
    for c in concepts_doc['concepts']:
        gid = c.get('goal_id') or (c['id'] if c['id'] in est_ids else None)
        if gid:
            grouped.setdefault(gid, []).append(c['id'])
            concept_to_goal[c['id']] = gid

    if est_ids and set(grouped) == set(est_ids):
        goals = []
        for g in estimate['goals']:
            gid = g['id']
            cids = set(grouped[gid])
            taught_in, practiced_in, reviewed_in, assessed_by = [], [], [], []
            for lesson in plan['lessons']:
                lid = lesson['id']
                l_cids = set(lesson.get('concepts', []) or [])
                q_cids = {cid for q in lesson['questions'] for cid in (q.get('concepts', []) or [])}
                if l_cids & cids or q_cids & cids:
                    if lesson.get('review_of') and any(by_day[r]['id'] in taught_in for r in lesson['review_of'] if r in by_day):
                        if lid not in reviewed_in:
                            reviewed_in.append(lid)
                    if any(q.get('taught_in', {}).get('lesson') == lid for q in lesson['questions'] if set(q.get('concepts', []) or []) & cids):
                        if lid not in taught_in:
                            taught_in.append(lid)
                    elif l_cids & cids and lid not in taught_in:
                        taught_in.append(lid)
                    if lesson.get('practice') and lid not in practiced_in:
                        practiced_in.append(lid)
                for q in lesson['questions']:
                    if set(q.get('concepts', []) or []) & cids:
                        assessed_by.append({'lesson_id': lid, 'question_id': q['id']})
                        t_ref = q.get('taught_in', {}).get('lesson')
                        if t_ref in by_id and t_ref not in taught_in:
                            taught_in.append(t_ref)
            goals.append({
                'id': gid,
                'description': g['outcome'],
                'core': True,
                'taught_in': taught_in,
                'practiced_in': practiced_in,
                'reviewed_in': reviewed_in,
                'assessed_by': assessed_by,
            })
        return {'plan_sha256': plan_sha256(plan), 'goals': goals}

    # Fallback: 1 goal per concept.
    goals = []
    for c in concepts_doc['concepts']:
        cid = c['id']
        taught_in, practiced_in, reviewed_in, assessed_by = [], [], [], []
        for lesson in plan['lessons']:
            lid = lesson['id']
            for q in lesson['questions']:
                if cid in (q.get('concepts', []) or []):
                    assessed_by.append({'lesson_id': lid, 'question_id': q['id']})
                    t_lid = q.get('taught_in', {}).get('lesson')
                    if t_lid in by_id and t_lid not in taught_in:
                        taught_in.append(t_lid)
                    if lesson.get('practice') and lid not in practiced_in:
                        practiced_in.append(lid)
            if cid in (lesson.get('concepts', []) or []):
                if lid not in taught_in:
                    taught_in.append(lid)
                if lesson.get('practice') and lid not in practiced_in:
                    practiced_in.append(lid)
            if lesson.get('review_of') and any(by_day[r]['id'] in taught_in for r in lesson['review_of'] if r in by_day):
                if lid not in reviewed_in:
                    reviewed_in.append(lid)
        goals.append({
            'id': cid,
            'description': c['name'],
            'core': bool(c.get('core', True)),
            'taught_in': taught_in,
            'practiced_in': practiced_in,
            'reviewed_in': reviewed_in,
            'assessed_by': assessed_by,
        })
    return {'plan_sha256': plan_sha256(plan), 'goals': goals}


def main():
    parser = argparse.ArgumentParser(description='Validate concept graph and optionally derive goal-map.json.')
    parser.add_argument('--concepts', type=Path, required=True)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--estimate', type=Path)
    parser.add_argument('--derive-goal-map', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        concepts_doc = json.loads(args.concepts.read_text(encoding='utf-8'))
        plan = json.loads(args.plan.read_text(encoding='utf-8')) if args.plan else None
        evidence = json.loads(args.evidence.read_text(encoding='utf-8')) if args.evidence else None
        estimate = json.loads(args.estimate.read_text(encoding='utf-8')) if args.estimate else None
        report = check_concepts(concepts_doc, plan=plan, evidence=evidence)
        if args.derive_goal_map:
            if plan is None:
                raise ValueError('--derive-goal-map 需要同时提供 --plan')
            derived = derive_goal_map(concepts_doc, plan, estimate)
            args.derive_goal_map.parent.mkdir(parents=True, exist_ok=True)
            args.derive_goal_map.write_text(json.dumps(derived, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding='utf-8')
        print(rendered, end='')
        return 0 if report['passed'] else 2
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
