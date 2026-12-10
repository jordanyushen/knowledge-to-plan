"""Tests for v2 schema, safe_calc, compile_items, evidence/concept checks, review packets, and mandatory gate."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from budget_evidence import evaluate_estimate
from build_course import build_course
from check_concepts import check_concepts, derive_goal_map
from check_evidence import check_evidence
from compile_items import compile_plan, plan_sha256
from lint_pedagogy import lint_pedagogy
from make_review_packets import make_review_packets, write_review_packets
from quality_gate import evaluate_quality_gate
from safe_calc import UnsafeExpressionError, eval_expr, format_numeric
from schema_upgrade import upgrade_plan_v1_to_v2
from test_workflow import fixture as v1_fixture
from validate_plan import validate_plan


def v2_fixture(days=2):
    sources = [{'id': 'src-sta', 'title': '时序分析讲义', 'locator': 'p.12 §3.1'}]
    concepts = {
        'schema_version': 1,
        'concepts': [
            {
                'id': 'sta-setup',
                'name': '建立时间检查与裕量',
                'terms': ['Setup', '建立时间', 'T_clk', 'Slack'],
                'core': True,
                'prereq': [],
                'evidence': ['ev-sta-1'],
            },
            {
                'id': 'sta-hold',
                'name': '保持时间检查与裕量',
                'terms': ['Hold', '保持时间', 'T_hold'],
                'core': True,
                'prereq': ['sta-setup'],
                'evidence': ['ev-sta-2'],
            },
        ],
    }
    evidence = {
        'schema_version': 1,
        'cards': [
            {
                'id': 'ev-sta-1',
                'source_id': 'src-sta',
                'locator': 'p.12 §3.1',
                'quote': 'Setup slack equals T_clk + T_skew - (T_cq + T_data_max + T_setup); lowering clock frequency increases T_clk (e.g. from 2.00 ns to 2.50 ns) and can fix setup violations.',
                'claim': '建立时间裕量公式包含周期 T_clk，将时钟周期从 2.00 ns 增大到 2.50 ns 可增大建立裕量。',
                'numbers': ['2.00', '2.50'],
                'illustrative': False,
            },
            {
                'id': 'ev-sta-2',
                'source_id': 'src-sta',
                'locator': 'p.14 §3.2',
                'quote': 'Hold check does not depend on T_clk; Hold slack = T_cq + T_data_min - T_hold - T_skew.',
                'claim': '保持时间检查不依赖时钟周期 T_clk。',
                'numbers': [],
                'illustrative': False,
            },
        ],
    }
    lessons = []
    for day in range(1, days + 1):
        cid = 'sta-setup' if day == 1 else 'sta-hold'
        ev_id = 'ev-sta-1' if day == 1 else 'ev-sta-2'
        lessons.append({
            'id': f'day-{day:03d}',
            'day': day,
            'title': '建立时间检查' if day == 1 else '保持时间检查',
            'objectives': ['计算并判断时序裕量', '识别常见计算误区'],
            'concepts': [cid],
            'activities': [
                {'kind': 'learn', 'minutes': 10},
                {'kind': 'practice', 'minutes': 8},
                {'kind': 'quiz', 'minutes': 6},
            ],
            'sections': [{
                'title': '核心公式与物理意义',
                'body': (
                    f'本节讲解 Setup 建立时间与 T_clk 周期裕量 Slack 计算 [[{ev_id}]]。'
                    if day == 1 else
                    f'本节讲解 Hold 保持时间与 T_hold 约束，保持检查与时钟周期无关 [[{ev_id}]]。'
                ),
                'example': '例如 T_clk=2.00ns 时裕量可由公式算出。',
                'claims': [{
                    'text': evidence['cards'][0]['claim'] if day == 1 else evidence['cards'][1]['claim'],
                    'evidence': [ev_id],
                }],
            }],
            'practice': {
                'prompt': '已知 T_clk=2.00, T_skew=0.10, T_cq=0.15, T_data_max=1.55, T_su=0.12，求 Setup Slack。',
                'params': {'T_clk': 2.00, 'T_skew': 0.10, 'T_cq': 0.15, 'T_dmax': 1.55, 'T_su': 0.12},
                'answer_expr': 'T_clk + T_skew - (T_cq + T_dmax + T_su)',
                'unit': 'ns',
                'round': 2,
                'solution_steps': ['2.00 + 0.10 = 2.10 ns', '0.15 + 1.55 + 0.12 = 1.82 ns', '2.10 - 1.82 = 0.28 ns'],
            },
            'takeaways': ['建立检查依赖 T_clk，保持检查不依赖 T_clk。'],
            'source_ids': ['src-sta'],
            'questions': [
                {
                    'id': 'q1',
                    'type': 'numeric_choice',
                    'level': 'apply',
                    'concepts': [cid],
                    'taught_in': {'lesson': f'day-{day:03d}', 'section': 0},
                    'prompt': '当 T_clk=2.00ns, T_skew=0.10ns, T_cq=0.15ns, T_dmax=1.55ns, T_su=0.12ns 时，Setup Slack 为：',
                    'params': {'T_clk': 2.00, 'T_skew': 0.10, 'T_cq': 0.15, 'T_dmax': 1.55, 'T_su': 0.12},
                    'unit': 'ns',
                    'round': 2,
                    'answer': {'expr': 'T_clk + T_skew - (T_cq + T_dmax + T_su)', 'expected': 0.28, 'why': '按建立检查公式计算得 {{result}}。'},
                    'distractors': [
                        {'expr': 'T_clk - T_skew - (T_cq + T_dmax + T_su)', 'misconception': 'skew-sign-flip', 'why': '把正偏斜符号弄反了。'},
                        {'expr': 'T_clk + T_skew - (T_dmax + T_su)', 'misconception': 'omit-tcq', 'why': '漏掉了发送触发器 T_cq。'},
                        {'expr': 'T_clk + T_skew - (T_cq + T_dmax)', 'misconception': 'omit-tsetup', 'why': '漏掉了建立时间 T_setup。'},
                    ],
                },
                {
                    'id': 'q2',
                    'type': 'single',
                    'level': 'understand',
                    'concepts': [cid],
                    'taught_in': {'lesson': f'day-{day:03d}', 'section': 0},
                    'prompt': '以下关于建立时间与保持时间对时钟周期 T_clk 依赖性的判断，哪项正确？',
                    'answer': {'text': '建立检查包含 T_clk，而保持检查不依赖 T_clk。', 'why': '建立检查跨一个周期，保持检查发生在同一有效沿，不依赖周期。'},
                    'distractors': [
                        {'text': '降频增大 T_clk 可以同时解决建立与保持违规。', 'misconception': 'freq-fixes-hold', 'why': '降频无法改变保持约束。'},
                        {'text': '保持检查依赖 T_clk，而建立检查与周期无关。', 'misconception': 'swap-setup-hold', 'why': '把建立和保持的周期依赖弄反了。'},
                        {'text': '两条检查公式都不包含时钟周期。', 'misconception': 'omit-clk', 'why': '建立检查需要包含 T_clk。'},
                    ],
                },
                {
                    'id': 'q3',
                    'type': 'single',
                    'level': 'analyze',
                    'concepts': [cid],
                    'taught_in': {'lesson': f'day-{day:03d}', 'section': 0},
                    'prompt': '若某路径 Setup Slack=+0.28ns 而 Hold Slack=-0.05ns，恰当修复方式是：',
                    'answer': {'text': '在数据路径插入适当 Delay Buffer 并确认 Setup 仍满足要求。', 'why': '插入数据延迟可垫高最小延迟以消除 Hold 负裕量。'},
                    'distractors': [
                        {'text': '降低工作频率以扩大时钟周期来修复 Hold 违规。', 'misconception': 'slow-clock-for-hold', 'why': 'Hold 检查与时钟周期无关，降频无效。'},
                        {'text': '增大组合逻辑最大延迟但不检验 Setup 裕量。', 'misconception': 'ignore-setup-impact', 'why': '加延迟会消耗 Setup 裕量，必须联检。'},
                        {'text': '在时钟路径上删除缓冲器使接收沿更晚到达。', 'misconception': 'wrong-skew-direction', 'why': '接收时钟更晚到达会进一步恶化 Hold 违规。'},
                    ],
                },
            ],
            'practice_pool': [{
                'id': 'p1',
                'type': 'numeric_choice',
                'level': 'apply',
                'concepts': [cid],
                'taught_in': {'lesson': f'day-{day:03d}', 'section': 0},
                'prompt': '加练：若 T_clk 变为 2.50ns（其余不变），Setup Slack 为：',
                'params': {'T_clk': 2.50, 'T_skew': 0.10, 'T_cq': 0.15, 'T_dmax': 1.55, 'T_su': 0.12},
                'unit': 'ns',
                'round': 2,
                'answer': {'expr': 'T_clk + T_skew - (T_cq + T_dmax + T_su)', 'why': 'T_clk 增大 0.50ns 后得 {{result}}。'},
                'distractors': [
                    {'expr': 'T_clk - T_skew - (T_cq + T_dmax + T_su)', 'misconception': 'skew-sign-flip', 'why': '偏斜符号弄反。'},
                ],
            }],
        })
        if day > 1:
            lessons[-1]['review_of'] = [1]
            lessons[-1]['review_pull'] = {'from': [-1], 'count': 2, 'prefer': 'wrong'}

    plan = {
        'schema_version': 2,
        'course': {
            'id': 'sta-v2-test',
            'title': '静态时序分析微课',
            'goal': '计算单条路径的建立时间与保持时间裕量并识别典型修复方向',
            'background': '数字逻辑基础',
            'days': days,
            'daily_minutes': 24,
            'timezone': 'Asia/Shanghai',
        },
        'sources': sources,
        'lessons': lessons,
    }
    estimate = {
        'schema_version': 1,
        'constraints': {'days': days, 'daily_minutes': 24},
        'original_goal': plan['course']['goal'],
        'selected_goal': plan['course']['goal'],
        'background': plan['course']['background'],
        'scope': {'mode': 'full', 'excluded': []},
        'prerequisite_basis': 'Assumes basic flip-flop concept.',
        'prerequisites': [{'skill': 'flip-flop', 'status': 'assumed', 'evidence': 'test fixture'}],
        'buffer_percent': 10,
        'buffer_reason': 'Small calculation buffer.',
        'goals': [{
            'id': 'sta-goal',
            'outcome': '计算建立与保持裕量',
            'source_ids': ['src-sta'],
            'basis': 'Two lessons with worked calculation.',
            'tasks': [
                {'kind': kind, 'count': 1, 'minutes_low': 2, 'minutes_high': 3, 'description': kind, 'basis': 'test'}
                for kind in ('learn', 'example', 'practice', 'feedback', 'review', 'quiz')
            ],
        }],
    }
    return plan, evidence, concepts, estimate


def perfect_reviews(plan, evidence=None, reviewer_model='independent-reviewer-x'):
    manifest, files = make_review_packets(plan, evidence=evidence)
    compiled, _ = compile_plan(plan, evidence=evidence)
    ans = {}
    for l in compiled['lessons']:
        for q in l['questions']:
            ans[f'{l["id"]}:{q["id"]}'] = q['correct_index']
        for pq in l.get('practice_pool', []) or []:
            ans[f'{l["id"]}:pool:{pq["id"]}'] = pq['correct_index']
    records = []
    for p in files['r1_blind_solve.jsonl']:
        key = p['packet_id'][3:]
        records.append({'packet_id': p['packet_id'], 'plan_sha256': p['plan_sha256'], 'reviewer_model': reviewer_model, 'selected_index': ans[key], 'ambiguous': False, 'confidence': 'high'})
    for p in files['r2_fact_check.jsonl']:
        records.append({'packet_id': p['packet_id'], 'plan_sha256': p['plan_sha256'], 'reviewer_model': reviewer_model, 'verdict': 'supported', 'reason': 'ok'})
    for p in files['r3_taught_in_lesson.jsonl']:
        key = p['packet_id'][3:]
        records.append({'packet_id': p['packet_id'], 'plan_sha256': p['plan_sha256'], 'reviewer_model': reviewer_model, 'answerable_from_text': True, 'selected_index': ans[key]})
    for p in files['r4_explanation_align.jsonl']:
        body_part, opt_part = p['packet_id'][3:].rsplit(':o', 1)
        is_c = int(opt_part) == ans[body_part]
        records.append({'packet_id': p['packet_id'], 'plan_sha256': p['plan_sha256'], 'reviewer_model': reviewer_model, 'aligned': True, 'stance': 'supports_option' if is_c else 'refutes_option'})
    return manifest, records


class SafeCalcTests(unittest.TestCase):
    def test_valid_expressions_and_formatting(self):
        self.assertAlmostEqual(eval_expr('T_clk + T_skew - (T_cq + T_dmax + T_su)', {'T_clk': 2.0, 'T_skew': 0.1, 'T_cq': 0.15, 'T_dmax': 1.55, 'T_su': 0.12}), 0.28)
        self.assertAlmostEqual(eval_expr('exp(-A * D0)', {'A': 1.0, 'D0': 0.0}), 1.0)
        self.assertEqual(format_numeric(0.2800001, 2, 'ns'), '0.28 ns')
        self.assertEqual(format_numeric(15, 0, '%'), '15%')
        self.assertEqual(format_numeric(-0.0, 2, '无量纲'), '0.00')

    def test_unsafe_expressions_rejected(self):
        for bad in ('__import__("os").system("ls")', '(1).__class__', 'open("x")', 'unknown_var + 1', '1/0', '2 ** 1000', 'round(1, ndigits=1)'):
            with self.subTest(bad=bad), self.assertRaises(UnsafeExpressionError):
                eval_expr(bad, {'x': 1})


class SchemaAndCompileTests(unittest.TestCase):
    def test_v2_validation_and_numeric_collision(self):
        plan, _, _, _ = v2_fixture()
        self.assertEqual(validate_plan(plan), [])
        # Colliding distractor expression must fail
        colliding = copy.deepcopy(plan)
        colliding['lessons'][0]['questions'][0]['distractors'][0]['expr'] = 'T_clk + T_skew - (T_cq + T_dmax + T_su)'
        self.assertTrue(any('碰撞' in e for e in validate_plan(colliding)))
        # Hand-written options/correct_index in v2 must fail
        hand = copy.deepcopy(plan)
        hand['lessons'][0]['questions'][0]['correct_index'] = 0
        self.assertTrue(any('不得手写' in e for e in validate_plan(hand)))

    def test_compile_shuffle_preserves_option_explanation_sync_and_balances_positions(self):
        plan, evidence, _, _ = v2_fixture(days=1)
        # Replicate to 100 questions to stress-test synchronization and balance
        base_q = copy.deepcopy(plan['lessons'][0]['questions'][1])
        plan['lessons'][0]['questions'] = []
        for idx in range(100):
            q = copy.deepcopy(base_q)
            q['id'] = f'q{idx + 1}'
            q['answer'] = {'text': f'正确选项-{idx}', 'why': f'正确解析-{idx}'}
            q['distractors'] = [
                {'text': f'错项A-{idx}', 'misconception': f'mA-{idx}', 'why': f'错解A-{idx}'},
                {'text': f'错项B-{idx}', 'misconception': f'mB-{idx}', 'why': f'错解B-{idx}'},
                {'text': f'错项C-{idx}', 'misconception': f'mC-{idx}', 'why': f'错解C-{idx}'},
            ]
            plan['lessons'][0]['questions'].append(q)
        compiled1, rep1 = compile_plan(plan, evidence=evidence)
        compiled2, rep2 = compile_plan(plan, evidence=evidence)
        self.assertEqual(compiled1, compiled2)
        self.assertEqual(rep1['compiled_plan_sha256'], rep2['compiled_plan_sha256'])
        self.assertLessEqual(rep1['max_position_ratio'], 0.40)
        self.assertLess(rep1['max_consecutive_run'], 4)
        for idx, q in enumerate(compiled1['lessons'][0]['questions']):
            ci = q['correct_index']
            self.assertEqual(q['options'][ci], f'正确选项-{idx}')
            self.assertEqual(q['explanations'][ci], f'正确解析-{idx}')
            for oi, (opt, exp) in enumerate(zip(q['options'], q['explanations'])):
                if oi != ci:
                    tag = opt.split('-')[0].replace('错项', '错解')
                    self.assertTrue(exp.startswith(tag))

    def test_upgrade_v1_to_v2_in_memory(self):
        v1 = v1_fixture()
        v2 = upgrade_plan_v1_to_v2(v1)
        self.assertEqual(v2['schema_version'], 2)
        self.assertEqual(v1['schema_version'], 1)
        self.assertEqual(validate_plan(v2), [])


class EvidenceAndConceptTests(unittest.TestCase):
    def test_evidence_substring_and_number_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_file = root / 'sta.txt'
            src_file.write_text('Setup slack equals T_clk + T_skew - (T_cq + T_data_max + T_setup); lowering clock frequency increases T_clk (e.g. from 2.00 ns to 2.50 ns) and can fix setup violations. Hold check does not depend on T_clk; Hold slack = T_cq + T_data_min - T_hold - T_skew.', encoding='utf-8')
            plan, evidence, _, _ = v2_fixture()
            plan['sources'][0]['path'] = str(src_file)
            rep = check_evidence(evidence, plan=plan)
            self.assertTrue(rep['passed'], rep)
            self.assertEqual(rep['stats']['quotes_substring_verified'], 2)

            bad_quote = copy.deepcopy(evidence)
            bad_quote['cards'][0]['quote'] = 'This sentence is fabricated.'
            self.assertFalse(check_evidence(bad_quote, plan=plan)['passed'])

            bad_num = copy.deepcopy(evidence)
            bad_num['cards'][0]['claim'] = '增大时钟周期 99 倍可修复违规。'
            bad_num['cards'][0]['numbers'] = []
            res = check_evidence(bad_num, plan=plan)
            self.assertFalse(res['passed'])
            self.assertEqual(res['errors'][0]['code'], 'claim_number_not_in_quote')

    def test_concepts_prereq_order_and_goal_map_derivation(self):
        plan, evidence, concepts, estimate = v2_fixture()
        self.assertTrue(check_concepts(concepts, plan=plan, evidence=evidence)['passed'])
        # Flip prereq so day-001 depends on day-002
        bad = copy.deepcopy(concepts)
        bad['concepts'][0]['prereq'] = ['sta-hold']
        bad['concepts'][1]['prereq'] = []
        res = check_concepts(bad, plan=plan, evidence=evidence)
        self.assertFalse(res['passed'])
        self.assertEqual(res['errors'][0]['code'], 'prereq_order_violation')

        for c in concepts['concepts']:
            c['goal_id'] = 'sta-goal'
        gm = derive_goal_map(concepts, plan, estimate)
        self.assertTrue(lint_pedagogy(plan, goal_map=gm, concepts=concepts)['passed'])


class LintAndGateTests(unittest.TestCase):
    def test_new_lint_rules_detect_defects(self):
        # 1. Explanation mismatch on v1
        p = v1_fixture()
        p['lessons'][0]['questions'][0]['explanations'][0] = '错误，只改单位会出错。'
        rep = lint_pedagogy(p)
        self.assertFalse(rep['passed'])
        self.assertIn('explanation_mismatch', {i['code'] for i in rep['issues']})

        # 2. Quiz time mismatch
        q8 = v1_fixture()
        q8['lessons'][0]['questions'] = [copy.deepcopy(q8['lessons'][0]['questions'][0]) for _ in range(8)]
        for k, item in enumerate(q8['lessons'][0]['questions']):
            item['id'] = f'q{k + 1}'
        self.assertIn('quiz_time_mismatch', {i['code'] for i in lint_pedagogy(q8)['issues']})

        # 3. v2 rules: taught_before_tested & practice_without_answer & level_distribution & implausible_distractor & hype
        v2, _, concepts, _ = v2_fixture()
        v2['lessons'][0]['questions'][0]['taught_in'] = {'lesson': 'day-002', 'section': 0}
        v2['lessons'][0]['practice'] = '请完成计算。'
        v2['lessons'][0]['sections'][0]['body'] += ' 如果不查就会流片必死。'
        v2['lessons'][0]['questions'][1]['distractors'][0]['text'] = '微波炉加热代替芯片电路'
        for q in v2['lessons'][0]['questions']:
            q['level'] = 'recall'
        codes = {i['code'] for i in lint_pedagogy(v2, concepts=concepts)['issues']}
        self.assertTrue({'taught_before_tested', 'practice_without_answer', 'hype_wording', 'implausible_distractor', 'level_distribution'} <= codes)

    def test_review_packets_hide_answers_and_gate_enforces_delivery(self):
        plan, evidence, concepts, estimate = v2_fixture()
        for c in concepts['concepts']:
            c['goal_id'] = 'sta-goal'
        goal_map = derive_goal_map(concepts, plan, estimate)
        budget = evaluate_estimate(estimate, 2, 24, plan)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkt_dir = root / 'packets'
            manifest = write_review_packets(plan, pkt_dir, evidence=evidence)
            r1_raw = (pkt_dir / 'r1_blind_solve.jsonl').read_text(encoding='utf-8')
            r3_raw = (pkt_dir / 'r3_taught_in_lesson.jsonl').read_text(encoding='utf-8')
            for forbidden in ('correct_index', 'explanations', 'answer', 'skew-sign-flip'):
                self.assertNotIn(forbidden, r1_raw)
                self.assertNotIn(forbidden, r3_raw)

            _, reviews = perfect_reviews(plan, evidence=evidence)
            gate_ok = evaluate_quality_gate(
                plan, reviews, packets_manifest=manifest, evidence=evidence,
                concepts=concepts, goal_map=goal_map, author_model='author-a', require_r4=True,
            )
            self.assertTrue(gate_ok['passed'], gate_ok)
            self.assertEqual(gate_ok['stats']['r1_agreement_rate'], 1.0)

            # Disagreement between two R1 reviewers must block
            disagreed = list(reviews)
            disagreed.append({**reviews[0], 'reviewer_model': 'reviewer-y', 'selected_index': (reviews[0]['selected_index'] + 1) % 4})
            gate_bad = evaluate_quality_gate(plan, disagreed, packets_manifest=manifest, evidence=evidence, concepts=concepts, goal_map=goal_map)
            self.assertFalse(gate_bad['passed'])
            self.assertIn('r1_disagreement', {i['code'] for i in gate_bad['open_issues']})

            # Build CLI without --quality-gate or --draft must exit 2
            for name, obj in [('plan.json', plan), ('estimate.json', estimate), ('budget.json', budget),
                              ('goal-map.json', goal_map), ('evidence.json', evidence),
                              ('concepts.json', concepts), ('gate.json', gate_ok)]:
                (root / name).write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
            cli = Path(__file__).with_name('build_course.py').resolve()
            blocked = subprocess.run([
                sys.executable, '-B', str(cli), '--plan', str(root / 'plan.json'),
                '--estimate', str(root / 'estimate.json'), '--budget', str(root / 'budget.json'),
                '--goal-map', str(root / 'goal-map.json'), '--output', str(root / 'out-blocked'),
                '--expected-days', '2', '--expected-daily-minutes', '24',
            ], capture_output=True, text=True)
            self.assertEqual(blocked.returncode, 2)
            self.assertFalse((root / 'out-blocked').exists())

            # --draft works and marks delivery_status=draft
            draft_out = root / 'out-draft'
            draft_run = subprocess.run([
                sys.executable, '-B', str(cli), '--plan', str(root / 'plan.json'),
                '--estimate', str(root / 'estimate.json'), '--budget', str(root / 'budget.json'),
                '--goal-map', str(root / 'goal-map.json'), '--output', str(draft_out),
                '--expected-days', '2', '--expected-daily-minutes', '24', '--draft',
            ], capture_output=True, text=True)
            self.assertEqual(draft_run.returncode, 0, draft_run.stderr)
            self.assertEqual(json.loads((draft_out / 'delivery-report.json').read_text(encoding='utf-8'))['delivery_status'], 'draft')
            self.assertIn('"draft":true', (draft_out / 'index.html').read_text(encoding='utf-8'))

            # --quality-gate passes and builds quality_gated output
            gated_out = root / 'out-gated'
            res = build_course(
                plan, estimate, budget, goal_map, gated_out, 2, 24,
                quality_gate=gate_ok, evidence=evidence, concepts=concepts, author_model='author-a',
            )
            self.assertEqual(res['delivery_status'], 'quality_gated')
            self.assertTrue((gated_out / 'compiled-plan.json').is_file())


if __name__ == '__main__':
    unittest.main()
