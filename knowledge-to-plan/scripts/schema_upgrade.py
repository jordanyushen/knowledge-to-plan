#!/usr/bin/env python3
"""In-memory upgrade helpers from schema_version 1 plans to schema_version 2 views."""

import copy


def upgrade_question_v1_to_v2(question, lesson_id='', default_section=0):
    """Convert a v1 question (options/correct_index/explanations) to v2 structure."""
    if not isinstance(question, dict):
        raise ValueError('question 必须是对象')
    if 'answer' in question and 'distractors' in question:
        return copy.deepcopy(question)
    options = question.get('options') or []
    explanations = question.get('explanations') or []
    correct_idx = question.get('correct_index', 0)
    if not options or len(explanations) != len(options) or not isinstance(correct_idx, int) or not 0 <= correct_idx < len(options):
        raise ValueError(f'无法升级题目 {question.get("id")}: v1 字段不完整')
    answer = {
        'text': options[correct_idx],
        'why': explanations[correct_idx],
    }
    distractors = []
    for idx, (opt, exp) in enumerate(zip(options, explanations)):
        if idx == correct_idx:
            continue
        distractors.append({
            'text': opt,
            'misconception': f'legacy-unspecified-{idx}',
            'why': exp,
        })
    upgraded = {
        'id': question['id'],
        'type': 'single',
        'level': question.get('level', 'understand'),
        'concepts': question.get('concepts', ['legacy-unspecified']),
        'taught_in': question.get('taught_in', {'lesson': lesson_id, 'section': default_section}),
        'prompt': question['prompt'],
        'answer': answer,
        'distractors': distractors,
        'upgraded_from': 1,
    }
    return upgraded


def upgrade_plan_v1_to_v2(plan):
    """Return an in-memory v2 view of a v1 plan without altering the input dict."""
    if not isinstance(plan, dict):
        raise ValueError('plan 必须是对象')
    if plan.get('schema_version') == 2:
        return copy.deepcopy(plan)
    if plan.get('schema_version') != 1:
        raise ValueError('只支持从 schema_version 1 升级')
    upgraded = copy.deepcopy(plan)
    upgraded['schema_version'] = 2
    upgraded['upgraded_from'] = 1
    for lesson in upgraded.get('lessons', []):
        lid = lesson.get('id', '')
        lesson['questions'] = [
            upgrade_question_v1_to_v2(q, lesson_id=lid)
            for q in lesson.get('questions', [])
        ]
        if 'practice_pool' in lesson:
            lesson['practice_pool'] = [
                upgrade_question_v1_to_v2(q, lesson_id=lid)
                for q in lesson.get('practice_pool', [])
            ]
        if isinstance(lesson.get('practice'), str):
            lesson['practice'] = {
                'prompt': lesson['practice'],
                'legacy_text_only': True,
            }
    return upgraded
