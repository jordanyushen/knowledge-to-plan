#!/usr/bin/env node
'use strict';

// Synthetic browser-state smoke tests. No browser, packages, or network required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assets = path.join(__dirname, '..', 'assets', 'learning-site');
const script = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
const html = fs.readFileSync(path.join(assets, 'index.html'), 'utf8');
const clone = value => JSON.parse(JSON.stringify(value));
const fixture = {
  schema_version: 1,
  course: { id: 'synthetic-runtime-test', title: '合成测试课程', goal: '测试学习状态', background: '初学者', days: 4, daily_minutes: 17, timezone: 'Asia/Hong_Kong' },
  sources: [],
  lessons: [1, 2, 3, 4].map(day => ({
    id: 'lesson-' + day, day, title: '合成课程 ' + day, objectives: ['理解测试要点'],
    activities: [{ kind: 'reading', minutes: 17 }], sections: [{ title: '合成内容', body: '这是一段完全虚构的教学内容。' }],
    takeaways: ['记录进步'], source_ids: [],
    questions: Array.from({ length: day === 1 ? 2 : 1 }, (_, index) => ({
      id: 'question-' + index, prompt: `合成问题 ${day}-${index}`, options: ['错误选项甲', '正确选项', '错误选项乙'],
      correct_index: 1, explanations: ['甲错误的具体原因', '正确选项的具体原因', '乙错误的具体原因']
    }))
  }))
};

function launch(data, storage = new Map(), hash = '', unavailable = false, now = Date.now(), reducedMotion = true, Parser) {
  const walk = element => element.children.flatMap(child => [child, ...walk(child)]);
  class Element {
    constructor(tagName) {
      this.tagName = tagName; this.children = []; this.events = {}; this.attributes = {}; this.className = ''; this._text = '';
      this.style = { setProperty(name, value) { this[name] = String(value); } };
      this.classList = {
        toggle: name => { const present = this.className.split(' ').includes(name); present ? this.classList.remove(name) : this.classList.add(name); return !present; },
        add: name => { this.className = [...new Set([...this.className.split(' ').filter(Boolean), name])].join(' '); },
        remove: name => { this.className = this.className.split(' ').filter(value => value !== name).join(' '); }
      };
    }
    get textContent() { return this._text + this.children.map(child => child.textContent).join(''); }
    set textContent(value) { this._text = String(value); this.replaceChildren(); }
    append(...elements) { for (const element of elements) { element.remove(); element.parent = this; this.children.push(element); } }
    replaceChildren(...elements) { for (const child of this.children) child.parent = null; this.children = []; this.append(...elements); }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return this.attributes[name]; }
    removeAttribute(name) { delete this.attributes[name]; }
    addEventListener(name, handler) { this.events[name] = handler; }
    focus() { this.focused = true; document.activeElement = this; }
    querySelector(selector) { return walk(this).find(element => selector.startsWith('.') ? element.className.split(' ').includes(selector.slice(1)) : element.tagName === selector); }
    click() { if (!this.disabled) return this.events.click?.({ target: this }); }
  }
  const body = new Element('body');
  for (const match of html.matchAll(/id="([^"]+)"/g)) { const element = new Element('div'); element.id = match[1]; body.append(element); }
  function importNode(node, deep) {
    const element = new Element(node.nodeType === 1 ? node.localName : '#text');
    element.namespaceURI = node.namespaceURI;
    if (node.nodeType !== 1) element.textContent = node.textContent || '';
    else {
      for (const attr of node.attributes) element.setAttribute(attr.name, attr.value);
      if (deep) for (const child of node.childNodes) element.append(importNode(child, true));
    }
    return element;
  }
  const document = { body, createElement: tag => new Element(tag), importNode, getElementById: id => walk(body).find(element => element.id === id), addEventListener: (name, handler) => { handlers['document:' + name] = handler; } };
  const handlers = {}, location = { hash }, downloads = [];
  let tick = now;
  class TestDate extends Date {
    constructor(...args) { super(...(args.length ? args : [tick])); }
    static now() { return ++tick; }
  }
  class TestURL extends URL { static createObjectURL(blob) { downloads.push(blob); return 'blob:synthetic-export'; } static revokeObjectURL() {} }
  const context = {
    document, window: { COURSE: clone(data), addEventListener: (name, handler) => { handlers[name] = handler; }, setInterval: handler => { handlers.interval = handler; return 1; }, matchMedia: () => ({ matches: reducedMotion }) }, location,
    history: { replaceState: (_state, _title, nextHash) => { location.hash = nextHash; } },
    localStorage: {
      getItem: key => { if (unavailable === true) throw new Error('Synthetic storage failure'); return storage.get(key) ?? null; },
      setItem: (key, value) => { if (unavailable === true || (typeof unavailable === 'number' && value.length > unavailable)) throw new Error('Synthetic storage failure'); storage.set(key, value); },
      removeItem: key => storage.delete(key)
    },
    URL: TestURL, Blob, Date: TestDate, Intl, DOMParser: Parser, setTimeout: handler => { handler(); }
  };
  vm.runInNewContext(script, context, { filename: 'learning-site/app.js' });
  const get = id => { const element = document.getElementById(id); assert.ok(element, 'Missing element: ' + id); return element; };
  const click = (label, root = 'content') => {
    const element = walk(get(root)).find(item => item.tagName === 'button' && item.textContent === label);
    assert.ok(element, 'Missing button: ' + label); assert.ok(!element.disabled, 'Disabled button: ' + label); return element.click();
  };
  const snapshot = () => {
    for (const value of storage.values()) { const candidate = JSON.parse(value); if (candidate.course_id === data.course.id) return candidate; }
    assert.fail('No course-namespaced state was saved');
  };
  return {
    get, click, snapshot, storage, location, handlers, downloads,
    activeElement: () => document.activeElement,
    all(root = 'content') { return walk(get(root)); },
    advanceTo(timestamp) { tick = timestamp; },
    choose(index) { const radio = get('answer-option-' + index); assert.ok(!radio.disabled); radio.checked = true; radio.events.change({ target: radio }); },
    async import(payload, size = 1) { const input = get('import-file'); input.files = [{ size, text: async () => JSON.stringify(payload) }]; await input.events.change({ target: input }); },
    note(text) { const input = get('lesson-notes'); input.value = text; input.events.input({ target: input }); }
  };
}

async function main() {
  testLongAuthorText();
  for (const token of ['STYLE', 'COURSE_JSON', 'SCRIPT']) assert.equal(html.split('{{' + token + '}}').length - 1, 1, 'Each replacement token occurs once');
  let mainClock = Date.now();
  const start = storage => launch(fixture, storage, '#day-1', false, mainClock += 10000);
  const store = new Map(); let ui = start(store);
  assert.match(ui.get('course-meta').textContent, /4 天.*17 分钟/);
  ui.click('03 当日测验', 'study-tabs'); ui.choose(0); ui.click('提交答案');
  assert.equal(ui.get('progress-percent').textContent, '0%', 'Wrong answers cannot pass a lesson');
  for (const explanation of fixture.lessons[0].questions[0].explanations) assert.ok(ui.get('content').textContent.includes(explanation), 'Each option has an explanation');
  ui.click('再试一次'); ui.choose(1); ui.click('提交答案');
  assert.equal(ui.get('progress-percent').textContent, '0%', 'One correct answer cannot pass a two-question lesson');
  ui.click('下一题 →'); ui.choose(1); ui.click('提交答案');
  assert.equal(ui.get('progress-percent').textContent, '25%', 'All correct answers pass exactly one of four lessons');
  const records = ui.snapshot().answers, ids = Object.keys(records);
  assert.equal(records[ids[0]].attempts.length, 2, 'Retry retains wrong and correct attempts');
  ui.click('02 练习与笔记', 'study-tabs'); ui.note('合成的本地学习笔记'); ui.click('03 当日测验', 'study-tabs');

  ui = start(store);
  assert.ok(ui.get('content').textContent.includes('第 2 / 2 题'), 'Reload restores the question cursor and quiz view');
  assert.equal(ui.get('answer-option-1').checked, true, 'Reload restores the selected answer');
  assert.equal(ui.get('answer-option-1').disabled, true, 'Passed questions retain their submitted state');
  ui.get('wrong-book').click();
  assert.match(ui.get('content').textContent, /已(?:订正|掌握) · 历史保留/, 'Resolved wrong answers remain in history');
  ui.location.hash = '#day-3'; ui.handlers.hashchange(); assert.equal(ui.snapshot().lastDay, 3, 'Hash changes select the matching day');

  const changed = clone(fixture); changed.lessons[0].questions[0].prompt += '（修订）';
  const revised = launch(changed, new Map(store), '#day-1', false, mainClock += 10000), revisedRecords = revised.snapshot().answers;
  assert.equal(revised.get('progress-percent').textContent, '0%', 'Changed questions invalidate completion');
  assert.equal(Object.keys(revisedRecords).length, 1, 'Only changed question records are discarded');
  assert.ok(revisedRecords[ids[1]], 'Unchanged question records survive');

  ui = start(store);
  const before = ui.snapshot(), incoming = clone(before), now = mainClock + 1000;
  ui.advanceTo(now + 10);
  incoming.answers = {
    [ids[0]]: { ...before.answers[ids[0]], updated_at: now, attempts: [{ selected: 2, at: now - 1 }, { selected: 1, at: now }] },
    [ids[1]]: { ...before.answers[ids[1]], updated_at: now + 2, attempts: [{ selected: 0, at: now + 1 }, { selected: 1, at: now + 2 }] },
    'q:["unknown-lesson","unknown-question"]': clone(before.answers[ids[0]]),
    'q:["lesson-2","question-0"]': { ...before.answers[ids[0]], fingerprint: 'outdated-content' }
  };
  incoming.notes['l:lesson-1'] = { text: '合成的较新导入笔记', updated_at: now + 3 };
  await ui.import(incoming);
  assert.match(ui.get('notice').textContent, /合并了 2 道题.*2 条记录/, 'Import reports two accepted and two rejected records');
  const merged = ui.snapshot();
  assert.equal(Object.keys(merged.answers).length, 2, 'Import excludes unknown and mismatched fingerprints');
  assert.equal(merged.answers[ids[0]].attempts.length, 4, 'Import unions old and new attempt histories');
  assert.equal(merged.notes['l:lesson-1'].text, '合成的较新导入笔记', 'Newer imported notes win');
  assert.equal(ui.get('progress-percent').textContent, '25%', 'Merged valid completion remains complete');
  await ui.import(incoming); assert.equal(ui.snapshot().answers[ids[0]].attempts.length, 4, 'Repeated imports do not duplicate attempts');
  const olderNotes = clone(incoming); olderNotes.notes['l:lesson-1'] = { text: '合成的过期笔记', updated_at: 1 };
  await ui.import(olderNotes); assert.equal(ui.snapshot().notes['l:lesson-1'].text, '合成的较新导入笔记', 'Older imported notes cannot replace newer notes');
  const foreign = clone(incoming); foreign.course_id = 'different-synthetic-course';
  await ui.import(foreign); assert.match(ui.get('notice').textContent, /无法导入/, 'Other courses cannot overwrite state');
  ui.get('export-progress').click();
  const exported = JSON.parse(await ui.downloads[0].text()); assert.equal(exported.course_id, fixture.course.id); assert.equal(Object.keys(exported.answers).length, 2);

  const noQuiz = clone(fixture); noQuiz.course.id += '-no-quiz'; noQuiz.lessons[3].questions = [];
  const empty = launch(noQuiz, new Map(), '#day-4');
  assert.equal(empty.get('progress-percent').textContent, '0%', 'An empty question list cannot pass a lesson');
  const disabled = launch(fixture, new Map(), '#day-1', true);
  assert.equal(disabled.get('storage-warning').hidden, false, 'Unavailable local storage produces a visible warning');
  disabled.click('03 当日测验', 'study-tabs'); disabled.choose(1); disabled.click('提交答案');
  assert.ok(disabled.get('content').textContent.includes('答对了'), 'Learning continues without local storage');
  await testDashboard();
  await testDailyVolume();
  await testTimeIntegrityAndBackups();
  testContrast();
  testScientificContent();
  await testTieredQuestionsAndDraft();
  console.log('PASS: time quarantine/undated legacy records, focus restoration, large-backup recovery, text contrast; quiz gating/retry/completion, resume, fingerprints, deep links, history, import/export, notes, storage fallback; dashboard metrics, lesson navigation, calendar map, check-in idempotency, timezone boundaries, real-activity migration, backup validation, uncapped daily learning volume, scientific-content rendering/fallbacks, draft banner, practice solutions, practice pool, and daily review.');
}

async function testTieredQuestionsAndDraft() {
  const tiered = clone(fixture);
  tiered.course.id = 'tiered-draft-test';
  tiered.meta = { draft: true };
  tiered.lessons[0].practice = {
    prompt: '计算 500 毫米是多少米。',
    computed_answer: '0.50 米',
    solution_steps: ['500 ÷ 1000 = 0.50 米']
  };
  tiered.lessons[0].questions[0].concepts = ['len-conv'];
  tiered.lessons[0].questions[0].misconceptions = ['mult-1000', null, 'div-10'];
  tiered.lessons[0].practice_pool = [{
    id: 'pool-1', prompt: '加练：750 毫米是多少米？', options: ['0.75 米', '75 米'],
    correct_index: 0, explanations: ['750 ÷ 1000 = 0.75 米', '小数点少移了一位'],
    concepts: ['len-conv'], misconceptions: [null, 'div-10']
  }];
  tiered.lessons[1].review_pull = { from: [-1], count: 2, prefer: 'wrong' };

  const store = new Map();
  const ui = launch(tiered, store, '#day-1', false, Date.now());
  assert.equal(ui.get('draft-banner').hidden, false, 'Draft course displays visible draft banner');
  assert.ok(ui.get('draft-banner').textContent.includes('草稿'));

  const clean = clone(fixture);
  assert.equal(launch(clean, new Map(), '#day-1').get('draft-banner').hidden, true, 'Non-draft course hides draft banner');

  ui.click('02 练习与笔记', 'study-tabs');
  assert.ok(ui.get('content').textContent.includes('0.50 米'), 'Structured practice shows computed solution');
  assert.ok(ui.get('content').textContent.includes('500 ÷ 1000 = 0.50 米'), 'Structured practice shows solution steps');

  // Wrong answer triggers targeted follow-up from practice_pool without altering progress
  ui.click('03 当日测验', 'study-tabs');
  ui.choose(0);
  ui.click('提交答案');
  assert.ok(ui.get('wrong-followup-pool'), 'Wrong submission surfaces targeted practice_pool variant');
  assert.ok(ui.get('wrong-followup-pool').textContent.includes('750 毫米'));

  // Answering the practice pool item does not pass lesson or inflate threshold stat
  const poolRadio = ui.all('wrong-followup-pool').find(el => el.tagName === 'input' && el.value === '0');
  poolRadio.checked = true;
  poolRadio.events.change({ target: poolRadio });
  ui.click('提交查看解析', 'wrong-followup-pool');
  assert.equal(ui.get('progress-percent').textContent, '0%', 'Pool practice never passes the lesson');
  ui.get('dashboard-link').click();
  assert.equal(ui.get('stat-questions').textContent, '0 / 5', 'Pool practice does not count as threshold correct answer');
  assert.ok(ui.get('daily-review-panel'), 'Dashboard shows daily review panel for wrong/scheduled items');
  assert.ok(ui.get('daily-review-panel').textContent.includes('今日复习建议'));

  // Export and re-import retains pool_answers & review_answers, and old v1 backups without them work
  ui.get('export-progress').click();
  const exported = JSON.parse(await ui.downloads[0].text());
  assert.equal(Object.keys(exported.pool_answers).length, 1, 'Export preserves pool_answers');
  const legacyNoTier = clone(exported);
  delete legacyNoTier.pool_answers;
  delete legacyNoTier.review_answers;
  const restored = launch(tiered, new Map(), '#dashboard', false, Date.now() + 1000);
  await restored.import(legacyNoTier);
  assert.equal(restored.get('stat-completed').textContent, '0 / 4', 'Legacy backup without tiered keys imports cleanly');

  // Optional Outlook ICS export view works offline without affecting progress
  ui.get('outlook-sync-open').click();
  assert.ok(ui.get('content').textContent.includes('下载 Outlook 日历'));
  ui.get('outlook-download-ics').click();
  const icsText = await ui.downloads[ui.downloads.length - 1].text();
  assert.ok(icsText.includes('METHOD:PUBLISH'), 'Outlook ICS includes METHOD:PUBLISH');
  assert.ok(icsText.includes('X-MICROSOFT-CDO-BUSYSTATUS:BUSY'), 'Outlook ICS marks busy status');
  assert.ok(icsText.includes('BEGIN:VALARM'), 'Outlook ICS includes reminder alarm');
  assert.equal(icsText.split('BEGIN:VEVENT').length - 1, 4, 'Outlook ICS emits one event per lesson');
}

function testScientificContent() {
  const stem = clone(fixture), section = stem.lessons[0].sections[0];
  const formula = {
    title: '欧姆电阻中的电流', expression: 'I = U/R', explanation: '电压除以电阻得到电流。',
    variables: [{ symbol: 'I', meaning: '电流', unit: 'A' }, { symbol: 'U', meaning: '电阻两端电压', unit: 'V' }, { symbol: 'R', meaning: '电阻', unit: 'Ω' }],
    conditions: '恒温欧姆电阻，R > 0。',
    mathml: '<math xmlns="http://www.w3.org/1998/Math/MathML"><mrow><mi>I</mi><mo>=</mo><mfrac><mi>U</mi><mi>R</mi></mfrac></mrow></math>'
  };
  const diagram = { title: '电路示意', svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><path d="M20 20H380V180H20Z" fill="none" stroke="black"/></svg>', alt: '电源与电阻构成闭合回路。', caption: '箭头表示约定的正电流方向，示意图不按比例。' };
  section.formulas = [formula]; section.diagrams = [diagram];
  const fallback = launch(stem, new Map(), '#day-1');
  for (const value of [formula.title, formula.expression, formula.explanation, formula.conditions, '电阻两端电压', 'A', 'V', 'Ω', diagram.caption]) assert.ok(fallback.get('content').textContent.includes(value), 'Scientific content exposes: ' + value);
  assert.ok(fallback.get('content').textContent.includes('当前环境无法显示数学排版'), 'Unavailable native math parsing provides a visible readable fallback');
  const images = fallback.all().filter(el => el.tagName === 'img');
  assert.equal(images.length, 1, 'The diagram renders once');
  assert.equal(images[0].alt, diagram.alt, 'A diagram has its descriptive alternative text');
  assert.equal(decodeURIComponent(images[0].src.split(',')[1]), diagram.svg, 'The diagram is an embedded SVG rather than a network resource');
  assert.equal(fallback.get('progress-percent').textContent, '0%', 'Reading formulas and diagrams does not pass a lesson');

  const ns = 'http://www.w3.org/1998/Math/MathML';
  const text = value => ({ nodeType: 3, textContent: value });
  const node = (localName, childNodes = [], attributes = []) => ({ nodeType: 1, localName, namespaceURI: ns, childNodes, attributes });
  const mathRoot = () => node('math', [node('mrow', [node('mi', [text('I')]), node('mo', [text('=')]), node('mfrac', [node('mi', [text('U')]), node('mi', [text('R')])])])], [{ name: 'xmlns', value: ns, namespaceURI: 'http://www.w3.org/2000/xmlns/' }]);
  class ValidParser { parseFromString() { return { documentElement: mathRoot(), getElementsByTagName: () => [] }; } }
  const rendered = launch(stem, new Map(), '#day-1', false, Date.now(), true, ValidParser);
  const math = rendered.all().find(el => el.tagName === 'math');
  assert.ok(math, 'Validated native MathML is imported');
  assert.equal(math.namespaceURI, ns);
  assert.equal(math.getAttribute('aria-label'), formula.expression, 'The equation has an accessible expression');
  assert.equal(rendered.all().filter(el => el.tagName === 'mfrac').length, 1, 'The fraction remains structured MathML');
  assert.ok(!rendered.get('content').textContent.includes('未能正确解析'), 'Valid math does not warn');

  class BrokenParser { parseFromString() { return { documentElement: null, getElementsByTagName: () => [] }; } }
  const broken = launch(stem, new Map(), '#day-1', false, Date.now(), true, BrokenParser);
  assert.ok(broken.get('content').textContent.includes('数学排版未能正确解析'), 'Malformed math warns instead of failing the course');
  assert.ok(broken.get('content').textContent.includes(formula.expression), 'Malformed math retains its readable expression');
  class UnsafeParser { parseFromString() { const root = mathRoot(); root.childNodes.push(node('script', [text('bad()')])); return { documentElement: root, getElementsByTagName: () => [] }; } }
  const unsafe = launch(stem, new Map(), '#day-1', false, Date.now(), true, UnsafeParser);
  assert.equal(unsafe.all().filter(el => el.tagName === 'script').length, 0, 'Unexpected executable nodes cannot enter the document');
  assert.ok(unsafe.get('content').textContent.includes('数学排版未能正确解析'));
  class UnsafeAttributeParser { parseFromString() { const root = mathRoot(); root.attributes.push({ name: 'onclick', value: 'bad()', namespaceURI: null }); return { documentElement: root, getElementsByTagName: () => [] }; } }
  const badAttribute = launch(stem, new Map(), '#day-1', false, Date.now(), true, UnsafeAttributeParser);
  assert.equal(badAttribute.all().filter(el => el.tagName === 'math').length, 0, 'Unexpected event attributes reject the equation markup');
  for (const [mutate, reason] of [
    [root => root.childNodes[0].childNodes[2].childNodes.pop(), 'A fraction needs both numerator and denominator'],
    [root => root.childNodes[0].childNodes.splice(1, 1, text('=')), 'Bare operators cannot disappear between layout elements'],
    [root => root.childNodes[0].childNodes[0].attributes.push({ name: 'aria-label', value: 'child label', namespaceURI: null }), 'Accessible labels belong on the root math element'],
    [root => { root.childNodes[0].childNodes[0].childNodes = [text('\\frac{U}{R}')]; }, 'TeX commands cannot masquerade as rendered math'],
    [root => { root.childNodes = [node('mtable', [node('mi', [text('I')])])]; }, 'Math tables need rows rather than arbitrary direct children']
  ]) {
    class InvalidStructureParser { parseFromString() { const root = mathRoot(); mutate(root); return { documentElement: root, getElementsByTagName: () => [] }; } }
    const invalid = launch(stem, new Map(), '#day-1', false, Date.now(), true, InvalidStructureParser);
    assert.equal(invalid.all().filter(el => el.tagName === 'math').length, 0, reason);
    assert.ok(invalid.get('content').textContent.includes(formula.expression), reason + ': retain readable fallback');
    assert.ok(invalid.get('content').textContent.includes('数学排版未能正确解析'), reason + ': show a warning');
  }

  const simple = clone(stem); delete simple.lessons[0].sections[0].formulas[0].mathml;
  const unicode = launch(simple, new Map(), '#day-1');
  assert.ok(unicode.get('content').textContent.includes(formula.expression), 'Simple expressions do not require a math parser');
  assert.ok(!unicode.get('content').textContent.includes('当前环境无法显示数学排版'));
  const incomplete = clone(stem); incomplete.lessons[0].sections[0].formulas = [null]; incomplete.lessons[0].sections[0].diagrams = [null];
  const incompleteUI = launch(incomplete, new Map(), '#day-1');
  assert.ok(incompleteUI.get('content').textContent.includes('公式表达式缺失'));
  assert.ok(incompleteUI.get('content').textContent.includes('示意图内容缺失'));
}
function testLongAuthorText() {
  const long = clone(fixture);
  long.course.goal = '在每天的学习预算内练习、核对单位与解释过程。'.repeat(10) + '完整目标末尾。';
  long.lessons[0].title = '从长度单位换算逐步理解数量关系并通过独立计算核对学习结果';
  long.lessons[0].activities[0].kind = 'learn';
  const ui = launch(long);
  const details = ui.all().find(element => element.tagName === 'details');
  assert.ok(details, 'Long learning goals have an explicit disclosure instead of disappearing in a visual clamp');
  assert.ok(details.textContent.includes(long.course.goal), 'The full authored goal is retained verbatim');
  const fill = ui.all().find(element => element.className === 'progress-fill');
  assert.equal(fill.style.width, '0%', 'An unstarted course never paints fake progress');
  const link = ui.all('lesson-list').find(element => element.className === 'lesson-link');
  assert.equal(link.title, long.lessons[0].title, 'The full lesson title remains available in navigation');
  link.click();
  assert.ok(ui.get('content').textContent.includes('学习17 分钟'), 'The documented learn activity has a Chinese label');
  assert.ok(!ui.get('content').textContent.includes('learn17 分钟'));
}

async function testDashboard() {
  const morning = Date.parse('2026-11-02T02:00:00Z');
  const freshStore = new Map();
  let ui = launch(fixture, freshStore, '', false, morning);
  assert.equal(ui.location.hash, '#dashboard', 'A fresh course opens at its dashboard');
  assert.equal(ui.get('stat-completed').textContent, '0 / 4');
  assert.equal(ui.get('stat-questions').textContent, '0 / 5');
  assert.equal(ui.get('stat-review').textContent, '0');
  assert.equal(ui.get('stat-minutes').textContent, '0');
  assert.equal(ui.get('checkin-total').textContent, '0', 'Viewing the dashboard does not fabricate activity');
  assert.equal(Object.keys(ui.snapshot().checkins).length, 0);
  const lessonLinks = ui.all('lesson-list').filter(el => el.className.split(' ').includes('lesson-link'));
  assert.equal(lessonLinks.length, fixture.lessons.length, 'The lesson directory contains every lesson');
  assert.ok(lessonLinks.every((el, i) => el.getAttribute('aria-label').includes(String(i + 1))));
  lessonLinks[0].click();
  assert.equal(ui.location.hash, '#day-1', 'The lesson directory opens its selected lesson');
  ui.get('dashboard-link').click();
  const map = ui.get('checkin-map');
  const dates = ui.all('checkin-map').filter(el => el.tagName === 'button');
  assert.equal(map.children.length, 13, 'The map contains thirteen calendar weeks');
  assert.equal(dates.length, 91, 'The map includes all seven dates per week');
  assert.ok(dates.some(el => el.disabled), 'Future dates cannot be checked in');
  const todayCell = dates.find(el => el.className.split(' ').includes('is-today'));
  assert.ok(todayCell, 'The real current date is marked');
  const oldDate = dates.find(el => !el.disabled && el !== todayCell);
  oldDate.click();
  assert.equal(Object.keys(ui.snapshot().checkins).length, 0, 'Inspecting a past date cannot backfill activity');
  assert.ok(ui.get('checkin-detail').textContent, 'Map selection exposes readable date details');

  ui.get('today-checkin').click();
  assert.deepEqual(Object.keys(ui.snapshot().checkins), ['2026-11-02']);
  assert.equal(ui.snapshot().checkins['2026-11-02'].kind, 'manual');
  assert.equal(ui.get('checkin-total').textContent, '1');
  assert.equal(ui.get('checkin-streak').textContent, '1');
  assert.equal(ui.get('checkin-longest').textContent, '1');
  assert.equal(ui.get('stat-completed').textContent, '0 / 4', 'Check-in does not pass any quiz');
  const checked = clone(ui.snapshot().checkins);
  ui.get('today-checkin').click();
  assert.deepEqual(ui.snapshot().checkins, checked, 'Repeating same-day check-in does not change activity');
  ui = launch(fixture, freshStore, '', false, morning + 1000);
  assert.equal(ui.get('checkin-total').textContent, '1', 'Refresh keeps the check-in');

  ui.get('continue-learning').click();
  assert.equal(ui.location.hash, '#day-1', 'Continue opens the first incomplete lesson');
  ui.click('03 当日测验', 'study-tabs');
  const submit = ui.all().find(el => el.tagName === 'button' && el.textContent === '提交答案');
  assert.ok(submit.disabled, 'An unselected answer cannot be submitted');
  ui.choose(0);
  ui.click('提交答案');
  assert.equal(ui.snapshot().checkins['2026-11-02'].kind, 'study', 'A real submission upgrades manual activity');
  ui.get('dashboard-link').click();
  assert.equal(ui.location.hash, '#dashboard');
  assert.equal(ui.get('stat-review').textContent, '1', 'Wrong submissions count once as pending questions');
  assert.equal(ui.get('stat-completed').textContent, '0 / 4', 'Wrong answers remain incomplete');
  assert.equal(ui.get('checkin-total').textContent, '1', 'Many actions on one day count as one check-in');

  // Notes only create activity when the user records non-whitespace content.
  const noteStore = new Map();
  const notes = launch(fixture, noteStore, '#day-1', false, morning);
  notes.click('02 练习与笔记', 'study-tabs'); notes.note('   ');
  assert.equal(Object.keys(notes.snapshot().checkins).length, 0, 'Whitespace is not study activity');
  notes.note('已写出练习步骤');
  assert.equal(notes.snapshot().checkins['2026-11-02'].kind, 'study');
  notes.get('dashboard-link').click();
  assert.equal(notes.get('stat-completed').textContent, '0 / 4', 'Notes do not bypass the quiz');

  // Midnight follows the course timezone, regardless of the execution host timezone.
  const boundaryStore = new Map();
  let boundary = launch(fixture, boundaryStore, '', false, Date.parse('2026-11-02T15:59:00Z'));
  boundary.get('today-checkin').click();
  boundary = launch(fixture, boundaryStore, '', false, Date.parse('2026-11-02T16:01:00Z'));
  boundary.get('today-checkin').click();
  assert.deepEqual(Object.keys(boundary.snapshot().checkins).sort(), ['2026-11-02', '2026-11-03']);
  assert.equal(boundary.get('checkin-streak').textContent, '2', 'Consecutive course-local dates form a streak');
  // Keep the same live page open over midnight: timers and restored visibility update it.
  for (const trigger of ['interval', 'focus', 'document:visibilitychange']) {
    const live = launch(fixture, new Map(), '#dashboard', false, Date.parse('2026-11-02T15:59:00Z'));
    live.get('today-checkin').click();
    assert.ok(live.get('today-checkin').disabled, 'The old date is already checked in');
    live.advanceTo(Date.parse('2026-11-02T16:01:00Z'));
    assert.equal(typeof live.handlers[trigger], 'function', trigger + ' is registered');
    live.handlers[trigger]();
    assert.equal(live.get('today-checkin').disabled, false, trigger + ' enables the new day without reloading');
    assert.equal(live.get('checkin-total').textContent, '1', 'Calendar rollover does not create study activity');
    const current = live.all('checkin-map').filter(el => el.className.split(' ').includes('is-today'));
    assert.equal(current.length, 1);
    assert.ok(current[0].getAttribute('aria-label').startsWith('2026-11-03'), 'The map highlights the new course-local date');
    live.get('today-checkin').click();
    assert.deepEqual(Object.keys(live.snapshot().checkins).sort(), ['2026-11-02', '2026-11-03']);
    assert.equal(live.get('checkin-streak').textContent, '2', 'The next deliberate check-in records the new date');
  }
  const pacific = clone(fixture); pacific.course.timezone = 'Pacific/Honolulu';
  const otherZone = launch(pacific, new Map(), '', false, Date.parse('2026-11-02T02:00:00Z'));
  otherZone.get('today-checkin').click();
  assert.deepEqual(Object.keys(otherZone.snapshot().checkins), ['2026-11-01'], 'A different course timezone changes the date bucket');

  // Old schema-version-1 backups have no checkins: migrate only persisted evidence.
  const legacy = clone(notes.snapshot()); delete legacy.checkins;
  legacy.notes['l:lesson-1'] = { text: '旧记录中的真实笔记', updated_at: Date.parse('2026-10-30T02:00:00Z') };
  const l = fixture.lessons[1], q = l.questions[0], at = Date.parse('2026-10-31T03:00:00Z');
  legacy.answers = { ['q:' + JSON.stringify([l.id, q.id])]: {
    fingerprint: JSON.stringify([q.prompt, q.options, q.correct_index, q.explanations]),
    selected: q.correct_index, submitted: true, updated_at: at, attempts: [{ selected: q.correct_index, at }]
  } };
  const migrated = launch(fixture, new Map([['knowledge-to-plan:v1:' + fixture.course.id, JSON.stringify(legacy)]]), '#dashboard', false, morning);
  assert.deepEqual(Object.keys(migrated.snapshot().checkins).sort(), ['2026-10-30', '2026-10-31'], 'Legacy check-ins come from valid answers and nonempty notes');
  assert.equal(migrated.get('stat-completed').textContent, '1 / 4');
  assert.equal(migrated.get('stat-questions').textContent, '1 / 5');
  assert.equal(migrated.get('stat-minutes').textContent, '17', 'Minutes sum passed lessons’ planned activities');
  assert.equal(migrated.get('checkin-streak').textContent, '0', 'A broken streak does not continue through missing days');
  assert.equal(migrated.get('checkin-longest').textContent, '2');

  const backup = { schema_version: 1, course_id: fixture.course.id, answers: {}, notes: {}, checkins: {
    '2026-11-01': { at: Date.parse('2026-11-01T02:00:00Z'), kind: 'manual' },
    '2026-11-03': { at: Date.parse('2026-11-03T02:00:00Z'), kind: 'manual' },
    '2026-10-29': { at: Date.parse('2026-10-28T02:00:00Z'), kind: 'study' },
    '2026-02-30': { at: Date.parse('2026-03-02T02:00:00Z'), kind: 'manual' }
  } };
  await migrated.import(backup);
  assert.ok(migrated.snapshot().checkins['2026-11-01'], 'A valid historical check-in merges');
  assert.equal(migrated.snapshot().checkins['2026-11-03'], undefined, 'A future check-in is rejected');
  assert.equal(migrated.snapshot().checkins['2026-10-29'], undefined, 'A date that disagrees with its timestamp is rejected');
  assert.equal(migrated.snapshot().checkins['2026-02-30'], undefined, 'Impossible calendar dates are rejected');
  assert.equal(migrated.get('checkin-streak').textContent, '3', 'Before today’s activity, a streak ending yesterday remains current');
  await migrated.import(backup);
  assert.equal(Object.keys(migrated.snapshot().checkins).length, 3, 'Repeated backup imports do not duplicate days');
  migrated.get('export-progress').click();
  const exported = JSON.parse(await migrated.downloads[0].text());
  assert.equal(Object.keys(exported.checkins).length, 3, 'Exports include the actual activity map');
  migrated.location.hash = '#day-4'; migrated.handlers.hashchange();
  assert.equal(migrated.snapshot().lastDay, 4);
  migrated.location.hash = '#dashboard'; migrated.handlers.hashchange();
  assert.equal(migrated.get('stat-completed').textContent, '1 / 4', 'Dashboard links work through the hash router');
}

async function testDailyVolume() {
  const now = Date.parse('2026-11-02T12:00:00Z'), today = '2026-11-02';
  const ui = launch(fixture, new Map(), '#dashboard', false, now);
  const payload = () => ({ schema_version: 1, course_id: fixture.course.id, answers: {}, notes: {}, checkins: {} });
  const put = (target, lessonIndex, questionIndex, attempts) => {
    const l = fixture.lessons[lessonIndex], q = l.questions[questionIndex], latest = attempts[attempts.length - 1];
    target.answers['q:' + JSON.stringify([l.id, q.id])] = {
      fingerprint: JSON.stringify([q.prompt, q.options, q.correct_index, q.explanations]),
      selected: latest.selected, submitted: true, updated_at: latest.at, attempts
    };
  };
  const attempt = (time, selected = 1) => ({ selected, at: Date.parse(time) });
  const cell = day => ui.all('checkin-map').find(el => el.tagName === 'button' && el.getAttribute('aria-label')?.startsWith(day));
  const metric = id => Number(ui.get(id).textContent);
  const assertDay = (lessons, questions, minutes, message) => {
    assert.equal(metric('day-completed-count'), lessons, message + ': lessons');
    assert.equal(metric('day-question-count'), questions, message + ': unique questions');
    assert.equal(metric('day-planned-minutes'), minutes, message + ': planned minutes');
  };
  assertDay(0, 0, 0, 'Empty dashboard selects the real current date');
  const imported = payload();
  // Day 1 was first passed yesterday; a repeated correct submission today is activity only.
  put(imported, 0, 0, [attempt('2026-10-31T02:00:00Z'), attempt('2026-11-02T01:00:00Z')]);
  put(imported, 0, 1, [attempt('2026-11-01T02:00:00Z')]);
  put(imported, 1, 0, [attempt('2026-11-02T02:00:00Z', 0), attempt('2026-11-02T02:01:00Z', 0)]);
  await ui.import(imported);
  assertDay(0, 2, 0, 'Repeated wrong answers count activity without passing a lesson');
  assert.ok(cell(today).className.split(' ').includes('level-2'), 'Answering without a pass creates the activity shade');
  const beforeInspection = clone(ui.snapshot().checkins);
  cell('2026-11-01').click();
  assertDay(1, 1, 17, 'A lesson completes when all questions have first been answered correctly');
  assert.ok(ui.get('day-detail').textContent.includes(fixture.lessons[0].title), 'Daily details name the passed lesson');
  assert.deepEqual(ui.snapshot().checkins, beforeInspection, 'Inspecting a day does not create activity');
  cell(today).click();
  assertDay(0, 2, 0, 'Returning to today restores today’s totals');

  const corrected = payload();
  put(corrected, 1, 0, [attempt('2026-11-02T02:00:00Z', 0), attempt('2026-11-02T02:01:00Z', 0), attempt('2026-11-02T02:02:00Z')]);
  await ui.import(corrected);
  assertDay(1, 2, 17, 'Correcting one question passes its lesson once');
  const second = payload(); put(second, 2, 0, [attempt('2026-11-02T03:00:00Z')]);
  await ui.import(second);
  assertDay(2, 3, 34, 'Two lessons in one day exceed the daily plan without being capped');
  assert.ok(cell(today).className.split(' ').includes('level-3'), 'Two completed lessons deepen the heatmap');
  const third = payload(); put(third, 3, 0, [attempt('2026-11-02T04:00:00Z')]);
  await ui.import(third);
  assertDay(3, 4, 51, 'Three lessons accumulate all their planned minutes');
  assert.ok(cell(today).className.split(' ').includes('level-4'), 'Three completed lessons use the strongest shade');
  for (const l of fixture.lessons.slice(1)) assert.ok(ui.get('day-detail').textContent.includes(l.title), 'Daily details include every passed lesson');
  assert.match(cell(today).getAttribute('aria-label'), /完成\s*3\s*课.*答题\s*4\s*道.*计划\s*51\s*分钟/, 'The heatmap exposes daily quantity to keyboard and screen-reader users');
  await ui.import(third); await ui.import(second); await ui.import(corrected);
  assertDay(3, 4, 51, 'Importing the same records repeatedly cannot inflate daily totals');
  ui.get('export-progress').click();
  const exported = JSON.parse(await ui.downloads[0].text());
  const restored = launch(fixture, new Map([['knowledge-to-plan:v1:' + fixture.course.id, JSON.stringify(exported)]]), '#dashboard', false, now + 1000);
  assert.equal(Number(restored.get('day-completed-count').textContent), 3, 'Backup restoration rebuilds the completed lesson count');
  assert.equal(Number(restored.get('day-question-count').textContent), 4, 'Backup restoration rebuilds the unique question count');
  assert.equal(Number(restored.get('day-planned-minutes').textContent), 51, 'Backup restoration rebuilds uncapped planned minutes');

  const future = payload(); put(future, 1, 0, [attempt('2026-11-02T14:00:00Z')]);
  const futureUI = launch(fixture, new Map(), '#dashboard', false, now);
  await futureUI.import(future);
  assert.equal(Number(futureUI.get('day-completed-count').textContent), 0, 'Future answer times cannot create a daily completion');
  assert.equal(Number(futureUI.get('day-question-count').textContent), 0, 'Future answer times cannot create daily answered volume');
  assert.equal(Number(futureUI.get('day-planned-minutes').textContent), 0, 'Future answer times cannot create daily planned minutes');

  // Motion preferences affect presentation, while check-in and learning amounts stay the same.
  const animated = launch(fixture, new Map(), '#dashboard', false, now, false);
  assert.ok(animated.get('content').className.split(' ').includes('motion-enter'), 'A new view can animate when motion is allowed');
  animated.get('today-checkin').click();
  assert.equal(animated.all().filter(el => el.className === 'checkin-spark').length, 8, 'A deliberate check-in can celebrate once');
  assert.equal(Object.keys(animated.snapshot().checkins).length, 1, 'Celebration does not generate extra check-ins');
  assert.equal(Number(animated.get('day-completed-count').textContent), 0, 'Celebration cannot pass courses');
  assert.ok(!animated.get('content').className.split(' ').includes('motion-enter'), 'Same-view data updates do not replay the whole entrance');
  const reduced = launch(fixture, new Map(), '#dashboard', false, now, true);
  reduced.get('today-checkin').click();
  assert.equal(reduced.all().filter(el => el.className === 'checkin-spark').length, 0, 'Reduced-motion preference skips celebratory particles');
  assert.equal(Object.keys(reduced.snapshot().checkins).length, 1, 'Reduced-motion mode preserves the exact same check-in behavior');
}

async function testTimeIntegrityAndBackups() {
  const now = Date.parse('2026-11-02T12:00:00Z'), l = fixture.lessons[1], q = l.questions[0];
  const id = 'q:' + JSON.stringify([l.id, q.id]);
  const answer = at => ({ fingerprint: JSON.stringify([q.prompt, q.options, q.correct_index, q.explanations]), selected: 1, submitted: true, updated_at: at, attempts: [{ selected: 1, at }] });
  const payload = record => ({ schema_version: 1, course_id: fixture.course.id, answers: { [id]: record }, notes: {}, checkins: {} });
  const future = payload(answer(now + 3600000));
  const ui = launch(fixture, new Map(), '#dashboard', false, now);
  await ui.import(future);
  assert.equal(ui.get('stat-completed').textContent, '0 / 4', 'Future latest answers cannot pass a lesson');
  assert.equal(ui.get('stat-questions').textContent, '0 / 5', 'Future latest answers cannot count as correct');
  assert.equal(ui.get('day-question-count').textContent, '0', 'Future latest answers cannot create daily volume');
  assert.equal(ui.snapshot().answers[id], undefined, 'Future answers remain outside active progress');
  assert.deepEqual(ui.snapshot().quarantined[0].record, future.answers[id], 'Anomalous raw data is preserved without rewriting its timestamp');
  assert.match(ui.get('notice').textContent, /异常时间记录已单独保留/);
  await ui.import(future);
  assert.equal(ui.snapshot().quarantined.length, 1, 'Repeated anomalies are archived once');
  ui.get('export-progress').click();
  const backup = JSON.parse(await ui.downloads[0].text());
  const restored = launch(fixture, new Map(), '#dashboard', false, now);
  await restored.import(backup);
  assert.deepEqual(restored.snapshot().quarantined, backup.quarantined, 'Backup round trips preserve anomalies');
  restored.advanceTo(now + 7200000); restored.get('dashboard-link').click();
  assert.equal(restored.get('stat-completed').textContent, '0 / 4', 'An archive is not automatically promoted when time passes');

  const past = payload(answer(now - 60000));
  await ui.import(past);
  assert.equal(ui.get('stat-completed').textContent, '1 / 4');
  const conflict = clone(future); conflict.answers[id].selected = 0; conflict.answers[id].attempts[0].selected = 0;
  await ui.import(conflict);
  assert.equal(ui.snapshot().answers[id].selected, 1, 'Future wrong answers cannot overwrite valid progress');
  assert.equal(ui.get('stat-review').textContent, '0', 'Quarantined wrong answers cannot enter the active wrong book');
  const mixed = payload(answer(now - 30000)); mixed.answers[id].attempts.push({ selected: 0, at: now + 3600000 });
  await ui.import(mixed);
  assert.equal(ui.get('stat-completed').textContent, '1 / 4', 'Valid evidence in a mixed record survives');
  assert.equal(ui.snapshot().answers[id].attempts.some(a => a.at > now), false, 'Future attempts stay out of active history');
  assert.equal(ui.get('stat-review').textContent, '0');

  const legacy = payload(answer(0)); delete legacy.answers[id].updated_at; delete legacy.answers[id].attempts;
  const old = launch(fixture, new Map(), '#dashboard', false, now);
  await old.import(legacy);
  assert.equal(old.get('stat-completed').textContent, '1 / 4', 'An undated v1 backup retains its completion');
  assert.equal(old.get('day-completed-count').textContent, '0', 'An undated completion is not assigned to today');
  assert.equal(Object.keys(old.snapshot().checkins).length, 0, 'Undated history cannot manufacture check-ins');
  assert.match(old.get('progress-date-note').textContent, /1 课的通过日期未知/);
  old.get('export-progress').click();
  const oldBackup = JSON.parse(await old.downloads[0].text());
  const oldRestored = launch(fixture, new Map([['knowledge-to-plan:v1:' + fixture.course.id, JSON.stringify(oldBackup)]]), '#dashboard', false, now);
  assert.equal(oldRestored.get('stat-completed').textContent, '1 / 4', 'Undated legacy completion survives another refresh');
  assert.match(oldRestored.get('progress-date-note').textContent, /通过日期未知/);
  await oldRestored.import(past);
  assert.equal(oldRestored.get('day-completed-count').textContent, '0', 'Later dated review cannot invent an originally unknown first-pass date');
  assert.match(oldRestored.get('progress-date-note').textContent, /通过日期未知/);
  const hiddenFuture = clone(future); delete hiddenFuture.answers[id].updated_at;
  const suspicious = launch(fixture, new Map(), '#dashboard', false, now);
  await suspicious.import(hiddenFuture);
  assert.equal(suspicious.get('stat-completed').textContent, '0 / 4', 'A future attempt cannot be disguised as undated legacy progress');
  const invalid = payload(answer(-1)); await suspicious.import(invalid);
  assert.equal(suspicious.get('stat-completed').textContent, '0 / 4', 'Negative timestamps are not treated as legacy dates');
  const existing = launch(fixture, new Map([['knowledge-to-plan:v1:' + fixture.course.id, JSON.stringify(future)]]), '#dashboard', false, now);
  assert.equal(existing.get('stat-completed').textContent, '0 / 4', 'Reload sanitizes an existing future record');
  assert.match(existing.get('notice').textContent, /异常时间记录/);

  const noteUI = launch(fixture, new Map(), '#day-1', false, now);
  noteUI.click('02 练习与笔记', 'study-tabs');
  assert.equal(noteUI.activeElement(), noteUI.get('study-tab-practice'), 'A tab switch restores focus to its new tab');
  noteUI.note('已保存的正常笔记');
  const noteConflict = payload(answer(now - 100)); noteConflict.notes['l:lesson-1'] = { text: '未来冲突笔记', updated_at: now + 3600000 };
  await noteUI.import(noteConflict);
  assert.equal(noteUI.get('lesson-notes').value, '已保存的正常笔记', 'Future notes cannot overwrite valid notes');
  noteUI.click('03 当日测验', 'study-tabs');
  assert.equal(noteUI.activeElement(), noteUI.get('study-tab-quiz'), 'Quiz tab selection retains keyboard context');
  noteUI.click('下一题 →');
  assert.equal(noteUI.activeElement(), noteUI.get('quiz-question-heading'), 'Next question focuses the new question heading');
  noteUI.click('上一题');
  assert.equal(noteUI.activeElement(), noteUI.get('quiz-question-heading'), 'Previous question focuses the new question heading');
  noteUI.click('2');
  assert.equal(noteUI.activeElement(), noteUI.get('quiz-question-heading'), 'Number navigation focuses the selected question heading');

  // A backup produced by this app must not be rejected solely by a 10 MiB file-size gate.
  const big = launch(fixture, new Map(), '#day-1', false, now);
  big.click('02 练习与笔记', 'study-tabs'); big.note('测'.repeat(4 * 1024 * 1024)); big.get('export-progress').click();
  assert.ok(big.downloads[0].size > 10 * 1024 * 1024, 'The exported fixture really exceeds the old import limit');
  const largeBackup = JSON.parse(await big.downloads[0].text());
  const recovered = launch(fixture, new Map(), '#day-1', false, now + 60000);
  await recovered.import(largeBackup, big.downloads[0].size);
  assert.equal(recovered.snapshot().notes['l:lesson-1'].text, largeBackup.notes['l:lesson-1'].text, 'Large exports can be imported without truncating notes');
  const quota = launch(fixture, new Map(), '#day-1', 1024, now);
  quota.click('02 练习与笔记', 'study-tabs'); quota.note('保留'.repeat(2000));
  assert.equal(quota.get('storage-warning').hidden, false, 'Storage quota exhaustion warns rather than claiming persistence');
  quota.get('export-progress').click();
  assert.equal(JSON.parse(await quota.downloads[0].text()).notes['l:lesson-1'].text.length, 4000, 'Quota failure leaves the full in-memory note available for export');
}

function testContrast() {
  const css = fs.readFileSync(path.join(assets, 'style.css'), 'utf8');
  const muted = /--muted:(#[0-9a-f]{6})/.exec(css)[1];
  const luminance = hex => {
    const rgb = hex.slice(1).match(/../g).map(x => parseInt(x, 16) / 255).map(x => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
    return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
  };
  for (const background of ['#f7f5ee', '#fffefa', '#edf0e7', '#f2f4ea', '#f4f6ed', '#f2f5eb']) {
    const ratio = (luminance(background) + 0.05) / (luminance(muted) + 0.05);
    assert.ok(ratio >= 4.5, `Muted small text must reach 4.5:1 on ${background}, measured ${ratio}`);
  }
  const track = /\.progress-track\{[^}]*border:1px solid (#[0-9a-f]{6})/.exec(css)[1];
  const sidebar = /progress\{[^}]*border:1px solid (#[0-9a-f]{6})/.exec(css)[1];
  const ratio = (a, b) => (Math.max(luminance(a), luminance(b)) + 0.05) / (Math.min(luminance(a), luminance(b)) + 0.05);
  assert.ok(ratio(track, '#244d3c') >= 3, 'The empty hero progress boundary is distinguishable from its background');
  assert.ok(ratio(sidebar, '#f7f5ee') >= 3, 'The empty sidebar progress boundary is distinguishable from its background');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
