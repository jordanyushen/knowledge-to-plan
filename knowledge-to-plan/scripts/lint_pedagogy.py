#!/usr/bin/env python3
"""Find teaching risks, never certify the truth or effectiveness of a course."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from compile_items import compile_plan
from validate_plan import validate_plan

REF_DIR = Path(__file__).resolve().parents[1] / 'references'


def _load_term_list(filename, fallback):
    path = REF_DIR / filename
    if not path.is_file():
        return list(fallback)
    terms = []
    for line in path.read_text(encoding='utf-8').splitlines():
        item = line.strip()
        if item and not item.startswith('#'):
            terms.append(item)
    return terms


_IMPLAUSIBLE_TERMS = _load_term_list(
    'implausible-terms.txt',
    ['宇宙微波背景', '微波炉', '木质', '古代武器', '废旧塑料', '彩色油漆', '时空混乱', '爆炸声', '常温超导'],
)
_HYPE_TERMS = _load_term_list(
    'hype-terms.txt',
    ['流片必死', '暴毙', '至高艺术', '彻底淘汰', '巅峰奇迹'],
)
_NEG_PREFIX_RE = re.compile(
    r'^(?:该选项)?(?:错误|不正确|不对|不是|并非|而非|无法|不能|不会|绝不|不可能|荒谬|无关|缺乏|混淆|忽略|漏掉|遗漏|正好相反|恰恰相反)'
)
_NEG_CONTRAST_RE = re.compile(
    r'(?:并非|而不是|而非|不是).{0,6}(?:收益|优势|目的|原因|特征|功能|定义|目标|缺点|设计目的)'
)
_NEG_CLAUSE_RE = re.compile(
    r'(?:错误地|非.{1,8}定义|不属于|不可能|绝不可能|无法消除|无法解决|不会提升|不是.{1,10}(?:格式|原因|定义|手段|载体)|不会在.{1,12}变成|并非追求|并不是.{1,8}(?:缺点|代价|原因))'
)
_PRECISE_NUM_RE = re.compile(r'(?<!第)(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)\s*(?:%|倍|℃|nm|μm|mm|小时|分钟|MHz|GHz|V\b|ns|ps|PPM)')
_PRACTICE_ANSWER_RE = re.compile(r'参考答案|参考解答|解答[:：]|预期产出|输出[:：]|答案[:：]|solution', re.I)


def plan_sha256(data):
    """Fingerprint JSON meaning; whitespace and object key order do not matter."""
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _evidence(value):
    return isinstance(value, list) and bool(value) and all(_text(item) for item in value)


def _exists_location(data, location):
    """Accept an existing, explicit JSON path, never a wildcard or executable path."""
    if not _text(location) or not location.startswith('$'):
        return False
    cursor, value = 1, data
    for token in re.finditer(r'\.([A-Za-z_][A-Za-z_0-9]*)|\[(\d+)\]', location[1:]):
        if token.start() + 1 != cursor:
            return False
        if token.group(1) is not None:
            if not isinstance(value, dict) or token.group(1) not in value:
                return False
            value = value[token.group(1)]
        else:
            index = int(token.group(2))
            if not isinstance(value, list) or index >= len(value):
                return False
            value = value[index]
        cursor = token.end() + 1
    return cursor == len(location)


def _broad_claim(goal):
    """Recognize explicit claims, excluding nearby negation within each clause.

    This deliberately narrow wording check is a review trigger, not language
    understanding. A negated exclusion never suppresses a separate positive
    promise, including one following a contrast such as '但'.
    """
    pattern = re.compile(r'(?:掌握|精通).{0,8}(?:完整|全部|所有)|(?:完整|全部|所有).{0,8}(?:掌握|精通)|完整.{0,8}微积分|\bmaster\s+(?:all|the\s+entire)\b', re.I)
    clauses = re.split(r'[。！？!?；;，,\n]|但是|然而|不过|而是|但', goal)
    for clause in clauses:
        for match in pattern.finditer(clause):
            prefix = clause[:match.start()]
            if not re.search(r'(?:不含|不包括|不承诺|不涉及|不要求|并非|不是|不会|不保证|不代表).{0,8}$|\b(?:not|never)\s+.{0,8}$', prefix, re.I):
                return True
    return False


def _check_explanation_mismatch(question, check_distractor_overlap=True):
    """Detect obvious mismatches where the correct option's explanation refutes it or targets another option."""
    options = question.get('options') or []
    explanations = question.get('explanations') or []
    c_idx = question.get('correct_index')
    if not isinstance(c_idx, int) or not 0 <= c_idx < len(options) or len(explanations) != len(options):
        return None
    c_opt = options[c_idx].strip()
    c_exp = explanations[c_idx].strip()
    first_clause = re.split(r'[。；\n]', c_exp, maxsplit=1)[0].strip()

    if _NEG_PREFIX_RE.match(first_clause):
        return f'正确选项解析以否定判断开头（"{first_clause[:30]}..."），疑似与错误选项错位。'
    if _NEG_CONTRAST_RE.search(c_exp) and '而非' not in c_opt and '不是' not in c_opt:
        return f'正确选项解析在否定或说明副作用（"{first_clause[:32]}..."），疑似错位。'
    if _NEG_CLAUSE_RE.search(c_exp) and not any(m in c_exp for m in ('其他选项', '其余选项', '干扰项', '错误选项')):
        return f'正确选项解析出现反驳性措辞（"{first_clause[:32]}..."），疑似错位。'

    if not check_distractor_overlap:
        return None

    # Check if the opening subject of c_exp names another option's distinct token not in c_opt.
    for idx, opt in enumerate(options):
        if idx == c_idx:
            continue
        other = opt.strip()
        ascii_tokens = [t for t in re.findall(r'\b[A-Za-z][A-Za-z0-9_-]{2,}\b', other) if t.lower() not in c_opt.lower()]
        for tok in ascii_tokens:
            if re.match(r'^' + re.escape(tok) + r'(?:\b|[^A-Za-z0-9_])', first_clause, re.I):
                return f'正确选项解析首句直接以干扰项术语 "{tok}" 为主语（"{first_clause[:30]}..."），疑似错位。'
        other_zh = re.sub(r'[^\u4e00-\u9fff]', '', other)
        c_zh = re.sub(r'[^\u4e00-\u9fff]', '', c_opt)
        for pos in range(0, max(0, len(other_zh) - 4)):
            chunk = other_zh[pos:pos + 5]
            if chunk not in c_zh and chunk in first_clause:
                return f'正确选项解析首句引用干扰项片段 "{chunk}"（"{first_clause[:30]}..."），疑似错位。'
    return None


def _lesson_prose(lesson):
    parts = []
    for sec in lesson.get('sections', []) or []:
        for k in ('title', 'body', 'example'):
            if isinstance(sec.get(k), str):
                parts.append(sec[k])
    for t in lesson.get('takeaways', []) or []:
        if isinstance(t, str):
            parts.append(t)
    return '\n'.join(parts)


def _extract_key_terms_for_v1(question):
    """Extract English parenthetical terms and trailing noun phrases for v1 strict check."""
    prompt = question.get('prompt', '')
    terms = []
    for m in re.finditer(r'([\u4e00-\u9fff]{2,12})[（(]([A-Za-z][A-Za-z0-9\s/-]{2,})[)）]', prompt):
        parts = [p for p in re.split(r'[的在中和与或于把将对为由并及]', m.group(1)) if len(p) >= 2]
        if parts:
            terms.append(parts[-1])
        terms.append(m.group(2).strip())
    return list(dict.fromkeys(terms))


def lint_pedagogy(data, goal_map=None, review=None, min_questions=8, review_window=5,
                  scope_review_hours=12, strict=False, concepts=None, minutes_per_question=1.0):
    """Return risks and traceable review dispositions for one exact course.

    `passed` means no unresolved blocking risk, not fact verification. The optional
    goal map is author-supplied coverage evidence, not semantic proof. Review
    dispositions can waive heuristic risks only; structural and confirmed content
    defects cannot be waived. See references/pedagogy-review.md for file formats.
    """
    if type(min_questions) is not int or min_questions < 2:
        raise ValueError('min_questions must be an integer at least 2')
    if type(review_window) is not int or review_window < 1:
        raise ValueError('review_window must be a positive integer')
    if isinstance(scope_review_hours, bool) or not isinstance(scope_review_hours, (int, float)) or not math.isfinite(scope_review_hours) or scope_review_hours <= 0:
        raise ValueError('scope_review_hours must be a positive finite number')
    digest = plan_sha256(data)
    issues = []

    def add(code, severity, location, message, suggestion, waivable=True):
        issues.append(dict(code=code, severity=severity, location=location, message=message,
                           suggestion=suggestion, reviewed=False, resolved=False, waivable=waivable))

    structural = validate_plan(data)
    if structural:
        for index, message in enumerate(structural):
            add('structure_invalid', 'error', '$', message, '先修复课程结构再运行教学风险检查。', False)
        return dict(passed=False, plan_sha256=digest, issues=issues, facts_verified=False,
                    content_review_status='not_performed', content_findings=[])

    is_v2 = data.get('schema_version') == 2
    strict_mode = bool(strict or is_v2)
    compiled_data = compile_plan(data)[0] if is_v2 else data
    lessons = compiled_data['lessons']
    raw_lessons = data['lessons']
    by_id = {lesson['id']: lesson for lesson in lessons}
    groups = defaultdict(list)
    for i, lesson in enumerate(lessons):
        for j, question in enumerate(lesson['questions']):
            groups[len(question['options'])].append((question['correct_index'], f'$.lessons[{i}].questions[{j}]'))
            mismatch = _check_explanation_mismatch(question, check_distractor_overlap=not is_v2)
            if mismatch:
                add('explanation_mismatch', 'error', f'$.lessons[{i}].questions[{j}]',
                    mismatch, '核对每个选项与其解析是否一一对应，或升级为 v2 由程序自动打乱。', False)

    if not is_v2:
        for arity, questions in sorted(groups.items()):
            answers = [index for index, _ in questions]
            counts = Counter(answers)
            location = f'$.lessons[*].questions[options={arity}]'
            if len(answers) >= min_questions and len(counts) == 1:
                add('answer_position_constant', 'error', location,
                    f'{len(answers)}道{arity}选项题的正确项全部位于第{answers[0] + 1}个位置。',
                    '复核出题过程；重排时同步调整选项、正确索引和每项解析，再独立核对。')
            elif len(answers) >= min_questions and max(counts.values()) / len(answers) >= .75:
                add('answer_position_skew', 'warning', location,
                    f'{len(answers)}道{arity}选项题的答案位置集中度至少75%。',
                    '检查是否形成猜答案规律；不要求机械均匀，也不能只改正确索引。')
            if len(counts) > 1:
                longest = current = 1
                for previous, answer in zip(answers, answers[1:]):
                    current = current + 1 if answer == previous else 1
                    longest = max(longest, current)
                if longest >= 5:
                    add('answer_position_run', 'warning', location,
                        f'同选项数量题目中有连续{longest}题的正确位置相同。',
                        '检查长串相同答案是否来自作者默认值；保留合理题目内容。')

    days = len(lessons)
    review_days = [lesson['day'] for lesson in lessons if lesson.get('review_of')]
    if days >= 8:
        if not review_days:
            add('review_missing', 'warning', '$.lessons', '长课没有显式的跨课复习引用。',
                '安排早期检索、后续复习与迁移任务，并用review_of定位。')
        else:
            if review_days[0] > review_window + 1:
                index = review_days[0] - 1
                add('review_starts_late', 'warning', f'$.lessons[{index}].review_of',
                    f'首次显式复习直到第{review_days[0]}课，晚于默认{review_window}课窗口。',
                    '把重要基础的首次检索提前；具体间隔应按目标难度复核。')
            if any(end - start > review_window for start, end in zip(review_days, review_days[1:] + [days])):
                add('review_long_gap', 'warning', '$.lessons',
                    f'相邻复习节点或最后复习到结课的间隔超过{review_window}课。',
                    '检查核心目标是否在间隔内得到真实复习，而不只是添加引用。')
        if goal_map is None:
            add('goal_map_missing', 'warning', '$.lessons', '长课未提供目标—教学—练习—检查映射。',
                '提供绑定当前课程指纹的goal-map.json，再独立审阅实际内容覆盖。')

    goal = data['course']['goal']
    broad_claim = _broad_claim(goal)
    if broad_claim:
        add('goal_scope_review', 'warning', '$.course.goal', '目标包含完整掌握等宽泛承诺。',
            '把可观察的能力、覆盖边界和预算依据写清楚；关键词本身不能判断目标可行性。')
        hours = data['course']['days'] * data['course']['daily_minutes'] / 60
        if hours <= scope_review_hours:
            add('scope_budget_overclaim', 'error', '$.course.goal',
                f'完整掌握类目标只安排{hours:g}小时，触发项目默认≤{scope_review_hours:g}小时的范围审阅规则。',
                '缩小并重新估算可观察目标，或附该学习者、范围和任务的具体证据逐项复核；阈值不是学科学时下限。')

    placeholder = re.compile(r'后续(?:再)?补充|稍后(?:再)?(?:补充|完善)|待(?:生成|补充|完善)|详见未提供|\b(?:TODO|TBD|placeholder)\b', re.I)
    complex_math = re.compile(r'\\(?:frac|int|sqrt|sum)\b|\b(?:integral|sqrt)\s*\(|(?:\w|\))\s*/\s*\(')
    diagram_context = re.compile(r'电路|受力|坐标|几何|时序|流程|\b(?:circuit|coordinate|geometry|force diagram|timing diagram)\b', re.I)
    known_activities = {'learn', 'read', 'reading', 'practice', 'quiz', 'review', 'notes', 'exercise'}
    terms_by_concept = {}
    if isinstance(concepts, dict) and isinstance(concepts.get('concepts'), list):
        for c in concepts['concepts']:
            if isinstance(c, dict) and _text(c.get('id')) and isinstance(c.get('terms'), list):
                terms_by_concept[c['id']] = [t.strip() for t in c['terms'] if _text(t)]

    cumulative_prose = ''
    for i, lesson in enumerate(lessons):
        raw_lesson = raw_lessons[i]
        cumulative_prose += '\n' + _lesson_prose(lesson)
        quiz_minutes = 0
        has_quiz_activity = False
        for j, activity in enumerate(lesson['activities']):
            kind = activity['kind']
            if kind.lower() in {'quiz', 'test', '测验', '考核', '考试'}:
                has_quiz_activity = True
                quiz_minutes += activity['minutes']
            if re.fullmatch(r'[A-Za-z_ -]+', kind) and kind.lower() not in known_activities:
                add('activity_label_unknown', 'warning', f'$.lessons[{i}].activities[{j}].kind',
                    f'活动名“{kind}”没有已知中文标签。', '使用约定活动名或清楚的中文标签。')
        if has_quiz_activity and quiz_minutes < len(lesson['questions']) * minutes_per_question:
            add('quiz_time_mismatch', 'warning', f'$.lessons[{i}].activities',
                f'第{lesson["day"]}课测验安排{quiz_minutes}分钟，但门槛题有{len(lesson["questions"])}道（按每题{minutes_per_question:g}分钟计不足）。',
                '增加测验时间预算，或将超额题目移入加练题库 practice_pool。')

        # Practice answer completeness check (v2 or strict)
        if strict_mode and 'practice' in raw_lesson and raw_lesson['practice']:
            pr = raw_lesson['practice']
            has_answer = False
            if isinstance(pr, dict):
                has_answer = bool(_text(pr.get('answer_expr')) or _text(pr.get('answer_text')) or _text(pr.get('expected_output')) or pr.get('solution_steps'))
            elif isinstance(pr, str):
                has_answer = bool(_PRACTICE_ANSWER_RE.search(pr))
            if not has_answer:
                add('practice_without_answer', 'error', f'$.lessons[{i}].practice',
                    f'第{lesson["day"]}课的练习题缺少参考解答或预期产出步骤。',
                    '补充 answer_expr / answer_text 与 solution_steps 以便学习者自查。', False)

        # Question count, cognitive level, implausible distractors, and taught-before-tested
        if strict_mode:
            is_checkpoint = bool(lesson.get('checkpoint', False))
            rec_min = 10 if is_checkpoint else max(3, min(6, len(lesson.get('objectives', [])) * 2))
            if len(lesson['questions']) < rec_min:
                add('lesson_question_count', 'warning', f'$.lessons[{i}].questions',
                    f'第{lesson["day"]}课门槛题共{len(lesson["questions"])}道，低于建议下限{rec_min}道。',
                    '补充覆盖本课学习目标的门槛题，或标记 checkpoint 要求。')
            levels = [q.get('level') for q in raw_lesson['questions'] if q.get('level')]
            if len(levels) >= 3:
                recall_ratio = levels.count('recall') / len(levels)
                if recall_ratio > 0.40 or not any(lv in ('apply', 'analyze') for lv in levels):
                    add('level_distribution', 'warning', f'$.lessons[{i}].questions',
                        f'第{lesson["day"]}课题目认知层级偏记忆型（recall占比{recall_ratio:.0%}）。',
                        '减少纯记忆题至40%以内，并至少包含1道 apply 或 analyze 题目。')

        for j, question in enumerate(lesson['questions']):
            q_loc = f'$.lessons[{i}].questions[{j}]'
            c_idx = question['correct_index']
            c_len = len(re.sub(r'\s+', '', question['options'][c_idx]))
            for oi, opt in enumerate(question['options']):
                if oi == c_idx:
                    continue
                opt_clean = re.sub(r'\s+', '', opt)
                hit_term = next((t for t in _IMPLAUSIBLE_TERMS if t in opt), None)
                if hit_term or (len(question['options']) >= 3 and c_len >= 16 and len(opt_clean) < c_len * 0.35):
                    add('implausible_distractor', 'warning', f'{q_loc}.options[{oi}]',
                        f'干扰项“{opt[:24]}”疑似荒谬或长度明显失衡，可能无需专业知识即可排除。',
                        '改为对应真实学习误解的干扰项，并填写 misconception。')
                    break

            if is_v2:
                raw_q = raw_lessons[i]['questions'][j]
                taught = raw_q.get('taught_in', {})
                target = by_id.get(taught.get('lesson'))
                if target is None or target['day'] > lesson['day'] or taught.get('section', 0) >= len(target['sections']):
                    add('taught_before_tested', 'error', f'{q_loc}.taught_in',
                        f'题目 {question["id"]} 的 taught_in 指向不存在、越界或未来课次。',
                        '确保题目所考内容已在当前或此前课次的正文中明确讲解。', False)
                elif terms_by_concept:
                    q_terms = [t for cid in raw_q.get('concepts', []) for t in terms_by_concept.get(cid, [])]
                    if q_terms and not any(t.lower() in cumulative_prose.lower() for t in q_terms):
                        add('taught_before_tested', 'error', q_loc,
                            f'题目 {question["id"]} 涉及概念术语（{", ".join(q_terms[:3])}）未在本课或之前课次正文中出现。',
                            '在对应课次正文中补写概念讲解或调整 taught_in。', False)
            elif strict_mode:
                terms = _extract_key_terms_for_v1(question)
                missing = [t for t in terms if t.lower() not in cumulative_prose.lower()]
                if len(missing) >= 2:
                    add('taught_before_tested', 'error', q_loc,
                        f'题目 {question["id"]} 考查的关键术语（{", ".join(missing[:3])}）未在本课或之前课次正文中讲过。',
                        '先教后考：补充对应讲解或移除超纲题。', False)

        for j, section in enumerate(lesson['sections']):
            location = f'$.lessons[{i}].sections[{j}]'
            prose = '\n'.join(section.get(key, '') for key in ['title', 'body', 'example'] if isinstance(section.get(key, ''), str))
            if placeholder.search(prose):
                add('possible_placeholder', 'warning', location,
                    '讲解包含疑似占位或尚未提供资料的措辞。', '核实是否缺实际教学内容；引用这些措辞作反例时可记录依据。')
            if complex_math.search(prose):
                add('inline_math_review', 'warning', location,
                    '纯文本中出现复杂线性公式或未渲染的数学标记。',
                    '核对表达无歧义，必要时改用支持的MathML公式块并检查实际排版。')
            if diagram_context.search(prose) and not section.get('diagrams'):
                add('diagram_need_review', 'warning', location,
                    '涉及可能需要关系图的内容，但该节未附示意图。',
                    '按实际推理判断是否需要图；不是每个公式或相关词都必须配图。')
            hype = next((t for t in _HYPE_TERMS if t in prose), None)
            if hype:
                add('hype_wording', 'warning', location,
                    f'讲解出现夸大或情绪化修辞（“{hype}”），可能削弱工程与科学表达可信度。',
                    '改用克制、可验证的客观表述。')
            if strict_mode:
                raw_sec = raw_lesson['sections'][j]
                has_ev = bool(raw_sec.get('claims')) or bool(re.search(r'\[\[[A-Za-z0-9_.-]+\]\]', raw_sec.get('body', '') + raw_sec.get('example', '')))
                if not has_ev and _PRECISE_NUM_RE.search(raw_sec.get('body', '')):
                    add('unsourced_number', 'warning', location,
                        '正文出现带单位或百分比的精确数字，但未关联证据卡或标注“示意”。',
                        '补充 evidence 引用或标为 illustrative。')

    if goal_map is not None:
        if not isinstance(goal_map, dict) or goal_map.get('plan_sha256') != digest:
            add('goal_map_invalid', 'error', '$.goal_map', '目标映射缺失或指纹与当前课程不一致。',
                '根据当前课程重新核对映射，不复用过期记录。', False)
        elif not isinstance(goal_map.get('goals'), list) or not goal_map['goals']:
            add('goal_map_invalid', 'error', '$.goal_map.goals', '目标映射必须包含非空goals数组。',
                '逐目标填写教学、练习、检查和复习定位。', False)
        else:
            seen = set()
            for index, item in enumerate(goal_map['goals']):
                location = f'$.goal_map.goals[{index}]'
                if not isinstance(item, dict) or not _text(item.get('id')) or item.get('id') in seen or not _text(item.get('description')):
                    add('goal_map_invalid', 'error', location, '目标缺少唯一id或清楚的description。', '修复目标记录。', False)
                    continue
                seen.add(item['id'])
                core = item.get('core', True)
                if type(core) is not bool:
                    add('goal_map_invalid', 'error', location + '.core', 'core必须是布尔值。', '明确目标是否为核心目标。', False)
                refs = {}
                for field in ['taught_in', 'practiced_in', 'reviewed_in']:
                    value = item.get(field, [])
                    if not isinstance(value, list) or any(not _text(ref) or ref not in by_id for ref in value) or len(set(value)) != len(value):
                        add('goal_reference_invalid', 'error', location + '.' + field,
                            '目标定位必须是无重复的已存在课次ID数组。', '修正定位，不用标题或课次序号替代ID。', False)
                        refs[field] = []
                    else:
                        refs[field] = value
                for field in ['taught_in', 'practiced_in']:
                    if not refs[field]:
                        add('goal_coverage_missing', 'error', location + '.' + field,
                            f'目标“{item["description"]}”缺少{field}定位。', '补足实际内容后更新对应定位。', False)
                for ref in refs['practiced_in']:
                    pr_val = by_id[ref].get('practice')
                    pr_ok = _text(pr_val) or (isinstance(pr_val, dict) and (_text(pr_val.get('prompt')) or _text(pr_val.get('task'))))
                    if not pr_ok:
                        add('goal_practice_missing', 'error', location + '.practiced_in',
                            f'映射到的{ref}没有实际practice任务。', '提供练习输入与产出，再重新核对映射。', False)
                assessed = item.get('assessed_by', [])
                assessment_days = []
                if not isinstance(assessed, list) or not assessed:
                    add('goal_coverage_missing', 'error', location + '.assessed_by',
                        f'目标“{item["description"]}”没有检查题定位。', '补足检查任务并指向实际题目。', False)
                else:
                    for qi, ref in enumerate(assessed):
                        lesson = by_id.get(ref.get('lesson_id')) if isinstance(ref, dict) and _text(ref.get('lesson_id')) else None
                        if lesson is None or not _text(ref.get('question_id')) or ref['question_id'] not in {q['id'] for q in lesson['questions']}:
                            add('goal_reference_invalid', 'error', location + f'.assessed_by[{qi}]',
                                '检查定位必须引用实际lesson_id与question_id。', '修正定位。', False)
                        else:
                            assessment_days.append(lesson['day'])
                taught_days = [by_id[ref]['day'] for ref in refs['taught_in']]
                if taught_days and any(day < min(taught_days) for day in assessment_days):
                    add('goal_assessment_before_teaching', 'error', location + '.assessed_by',
                        '该目标的检查安排在其首次讲解之前。', '检查先修关系与映射；诊断题请与计分掌握检查分开。', False)
                if core and taught_days and min(taught_days) + review_window < days:
                    first = min(taught_days)
                    reviewed_days = [by_id[ref]['day'] for ref in refs['reviewed_in']]
                    if not reviewed_days:
                        add('goal_review_missing', 'error', location + '.reviewed_in',
                            '核心目标没有后续检索或复习定位。', '添加真实回忆/应用任务，再填写定位。')
                    elif not any(first < day <= first + review_window for day in reviewed_days):
                        add('goal_review_late', 'error', location + '.reviewed_in',
                            f'核心目标未在首次讲解后{review_window}课内复习。', '提前安排检索，或按目标难度提供可复核的间隔依据。')
            if strict_mode and isinstance(goal_map.get('goals'), list) and len(goal_map['goals']) >= 2:
                all_qids = [ref.get('question_id') for g in goal_map['goals'] if isinstance(g, dict) for ref in (g.get('assessed_by') or []) if isinstance(ref, dict)]
                if len(all_qids) >= 2 and len(set(all_qids)) == 1:
                    add('assessment_concentration', 'warning', '$.goal_map.goals',
                        f'所有目标的 assessed_by 全部指向同一题号 "{all_qids[0]}"，存在机械填充映射风险。',
                        '确保每个核心目标对应至少两道不同题号的评估任务。')

    findings = []
    if review is not None:
        if not isinstance(review, dict) or review.get('plan_sha256') != digest:
            add('review_invalid', 'error', '$.review', '复核记录缺失或指纹与当前课程不一致。',
                '复核当前版本后生成记录，不复用旧记录。', False)
        else:
            findings = review.get('content_findings', [])
            if not isinstance(findings, list):
                add('review_invalid', 'error', '$.review.content_findings', 'content_findings必须为数组。', '修复复核记录。', False)
                findings = []
            for index, finding in enumerate(findings):
                location = f'$.review.content_findings[{index}]'
                if (not isinstance(finding, dict) or finding.get('kind') not in ['formula', 'diagram', 'answer', 'fact', 'unit']
                        or not _exists_location(data, finding.get('location')) or not _text(finding.get('message'))
                        or not _evidence(finding.get('evidence')) or finding.get('status') not in ['open', 'resolved']):
                    add('review_invalid', 'error', location, '内容发现缺少类型、定位、消息、证据或明确状态。', '补足独立核算/来源定位。', False)
                elif finding['status'] == 'open':
                    add('confirmed_content_defect', 'error', finding['location'], finding['message'],
                        '修正实际内容并对新版本重新复核；不能豁免已确认错误。', False)
            resolutions = review.get('resolutions', [])
            if not isinstance(resolutions, list):
                add('review_invalid', 'error', '$.review.resolutions', 'resolutions必须为数组。', '修复逐项复核记录。', False)
                resolutions = []
            keys = set()
            for index, resolution in enumerate(resolutions):
                location = f'$.review.resolutions[{index}]'
                if (not isinstance(resolution, dict) or not _text(resolution.get('code')) or not _text(resolution.get('location'))
                        or not _text(resolution.get('rationale')) or not _evidence(resolution.get('evidence'))):
                    add('review_invalid', 'error', location, '逐项复核必须包含规则、精确位置、理由和证据定位。', '不使用全局忽略。', False)
                    continue
                key = (resolution['code'], resolution['location'])
                matching = [issue for issue in issues if (issue['code'], issue['location']) == key and issue['waivable']]
                if key in keys or not matching:
                    add('review_invalid', 'error', location, '复核条目重复、未匹配具体风险或试图豁免不可豁免错误。',
                        '仅按本报告中的规则和精确位置逐项复核。', False)
                else:
                    keys.add(key)
                    for issue in matching:
                        issue['reviewed'] = True
                        issue['resolved'] = True
                        issue['review'] = dict(rationale=resolution['rationale'], evidence=resolution['evidence'])

    return dict(passed=not any(issue['severity'] == 'error' and not issue['reviewed'] for issue in issues),
                plan_sha256=digest, issues=issues, facts_verified=False,
                content_review_status='findings_recorded' if findings else 'not_performed', content_findings=findings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('--goal-map', type=Path)
    parser.add_argument('--review', type=Path)
    parser.add_argument('--output', type=Path, help='保存报告；默认只输出到stdout')
    parser.add_argument('--min-questions', type=int, default=8)
    parser.add_argument('--review-window', type=int, default=5)
    parser.add_argument('--scope-review-hours', type=float, default=12, help='完整掌握承诺触发人工范围审阅的项目阈值，不是科学学时下限')
    parser.add_argument('--strict', action='store_true', help='对 v1 课程也启用 v2 严格教学质检规则')
    parser.add_argument('--concepts', type=Path)
    parser.add_argument('--minutes-per-question', type=float, default=1.0)
    args = parser.parse_args()
    try:
        read = lambda path: json.loads(path.read_text(encoding='utf-8')) if path else None
        report = lint_pedagogy(read(args.plan), read(args.goal_map), read(args.review),
                               args.min_questions, args.review_window, args.scope_review_hours,
                               strict=args.strict, concepts=read(args.concepts),
                               minutes_per_question=args.minutes_per_question)
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
        if args.output:
            args.output.write_text(rendered, encoding='utf-8')
        print(rendered, end='')
        return 0 if report['passed'] else 2
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({'passed': False, 'error': str(error), 'facts_verified': False}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
