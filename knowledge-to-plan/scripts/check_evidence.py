#!/usr/bin/env python3
"""Verify source quotes, number consistency, and evidence citations without trusting model judgment."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

NUMBER_RE = re.compile(r'(?<!第)(?<![A-Za-z0-9_])(\d[\d,]*(?:\.\d+)?)\s*(%?)')
SPECIFIC_LOCATOR_RE = re.compile(r'(?:p\.|pp\.|§|第\s*\d+\s*[页节段条行]|page|sec|section|line|para|图|表|公式)\s*\d*|^\d+:\d+', re.I)


def plan_sha256(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def normalize_for_match(text):
    normalized = unicodedata.normalize('NFKC', text or '')
    return re.sub(r'\s+', ' ', normalized).strip().lower()


def quote_in_source(quote, source_text):
    """Return True if all non-ellipsis segments of quote appear in order in source_text."""
    norm_source = normalize_for_match(source_text)
    if not norm_source:
        return False
    segments = [seg.strip() for seg in re.split(r'\.\.\.|…+', quote) if seg.strip()]
    if not segments:
        return False
    cursor = 0
    for seg in segments:
        norm_seg = normalize_for_match(seg)
        if not norm_seg:
            continue
        idx = norm_source.find(norm_seg, cursor)
        if idx == -1:
            return False
        cursor = idx + len(norm_seg)
    return True


def _extract_numbers(text):
    """Extract numeric tokens (ignoring '第N天/第N课' ordinal indices)."""
    if not isinstance(text, str):
        return []
    cleaned = re.sub(r'第\s*\d+\s*[天课节章节步题项]', '', text)
    cleaned = re.sub(r'\b(?:day|lesson|step|q)\s*[-_]?\s*\d+\b', '', cleaned, flags=re.I)
    results = []
    for match in NUMBER_RE.finditer(cleaned):
        raw_num, pct = match.group(1), match.group(2)
        canonical = raw_num.replace(',', '')
        results.append((raw_num, canonical, pct == '%'))
    return results


def _number_variants(canonical, is_pct=False):
    variants = {canonical}
    try:
        val = float(canonical)
        if val.is_integer():
            variants.add(str(int(val)))
        else:
            variants.add(f'{val:g}')
        if is_pct:
            frac = val / 100.0
            variants.add(f'{frac:g}')
    except ValueError:
        pass
    return variants


def _token_in_text(variants, target_text):
    norm = normalize_for_match(target_text).replace(',', '')
    for v in variants:
        pattern = r'(?<![0-9.])' + re.escape(v.lower()) + r'(?![0-9.])'
        if re.search(pattern, norm):
            return True
    return False


def check_evidence(evidence, plan=None, sources_root=None, cache_dir=None):
    errors = []
    warnings = []

    if not isinstance(evidence, dict):
        return {'passed': False, 'errors': [{'code': 'evidence_invalid', 'location': '$', 'message': 'evidence.json 必须是 JSON 对象'}], 'warnings': [], 'stats': {'cards': 0}}

    cards = evidence.get('cards')
    if not isinstance(cards, list) or not cards:
        return {'passed': False, 'errors': [{'code': 'evidence_invalid', 'location': '$.cards', 'message': 'cards 必须是非空数组'}], 'warnings': [], 'stats': {'cards': 0}}

    if plan is not None and evidence.get('plan_sha256'):
        if evidence['plan_sha256'] != plan_sha256(plan):
            errors.append({'code': 'evidence_stale', 'location': '$.plan_sha256', 'message': 'evidence.json 的 plan_sha256 与当前 plan.json 不一致'})

    sources_list = []
    if plan is not None and isinstance(plan.get('sources'), list):
        sources_list = plan['sources']
    elif isinstance(evidence.get('sources'), list):
        sources_list = evidence['sources']
    sources_by_id = {s['id']: s for s in sources_list if isinstance(s, dict) and _text(s.get('id'))}

    root_path = Path(sources_root).resolve() if sources_root else None
    cache_path = Path(cache_dir).resolve() if cache_dir else None

    seen_ids = set()
    cards_by_id = {}
    verified_quotes = 0

    for idx, card in enumerate(cards):
        loc = f'$.cards[{idx}]'
        if not isinstance(card, dict):
            errors.append({'code': 'card_invalid', 'location': loc, 'message': '证据卡必须是对象'})
            continue
        cid = card.get('id')
        if not _text(cid) or cid in seen_ids:
            errors.append({'code': 'card_id_invalid', 'location': loc + '.id', 'message': f'证据卡 id 缺失或重复: {cid!r}'})
            continue
        seen_ids.add(cid)
        cards_by_id[cid] = card

        sid = card.get('source_id')
        if not _text(sid):
            errors.append({'code': 'card_source_missing', 'location': loc + '.source_id', 'message': '缺少 source_id'})
            continue
        if sources_by_id and sid not in sources_by_id:
            errors.append({'code': 'card_source_unknown', 'location': loc + '.source_id', 'message': f'未知来源 ID: {sid}'})
            continue

        illustrative = bool(card.get('illustrative', False))
        claim = card.get('claim', '')
        if not _text(claim):
            errors.append({'code': 'card_claim_missing', 'location': loc + '.claim', 'message': '证据卡缺少 claim'})
            continue

        if illustrative:
            if '示意' not in claim and '示意' not in str(card.get('locator', '')) and 'illustrative' not in claim.lower():
                warnings.append({'code': 'illustrative_unlabelled', 'location': loc, 'message': f'证据卡 {cid} 标为 illustrative，但文字未注明“示意”'})
            continue

        quote = card.get('quote')
        locator = card.get('locator', '')
        if not _text(quote):
            errors.append({'code': 'missing_quote', 'location': loc + '.quote', 'message': f'非示意证据卡 {cid} 必须提供原文 quote'})
            continue
        if not _text(locator):
            errors.append({'code': 'missing_locator', 'location': loc + '.locator', 'message': f'证据卡 {cid} 必须提供具体定位 locator'})
        elif not SPECIFIC_LOCATOR_RE.search(locator) and len(quote.strip()) < 15:
            warnings.append({'code': 'locator_vague', 'location': loc + '.locator', 'message': f'证据卡 {cid} 定位 "{locator}" 缺少具体页/节号且摘录较短'})

        # Verify quote against local file or cached snapshot if available.
        src = sources_by_id.get(sid, {})
        source_text = None
        if _text(src.get('path')):
            candidate = Path(src['path'])
            if not candidate.is_absolute() and root_path is not None:
                candidate = root_path / candidate
            if candidate.is_file():
                source_text = candidate.read_text(encoding='utf-8', errors='replace')
            else:
                warnings.append({'code': 'source_file_missing', 'location': loc, 'message': f'本地来源文件不存在，无法核对摘录: {candidate}'})
        elif _text(src.get('url')) and cache_path is not None:
            for name in (f'{sid}.txt', hashlib.sha256(src['url'].encode('utf-8')).hexdigest() + '.txt'):
                cached = cache_path / name
                if cached.is_file():
                    source_text = cached.read_text(encoding='utf-8', errors='replace')
                    break
            if source_text is None:
                warnings.append({'code': 'quote_unverified', 'location': loc, 'message': f'URL 来源 {sid} 无本地缓存文本，未执行子串核对'})
        elif _text(src.get('url')):
            warnings.append({'code': 'quote_unverified', 'location': loc, 'message': f'URL 来源 {sid} 未提供本地缓存目录，未执行子串核对'})

        if source_text is not None:
            if not quote_in_source(quote, source_text):
                errors.append({'code': 'quote_not_in_source', 'location': loc + '.quote', 'message': f'证据卡 {cid} 的摘录未在来源 {sid} 原文中找到'})
            else:
                verified_quotes += 1

        # Verify numerical consistency between claim, explicit numbers, and quote.
        declared_numbers = card.get('numbers', [])
        if not isinstance(declared_numbers, list):
            errors.append({'code': 'card_numbers_invalid', 'location': loc + '.numbers', 'message': 'numbers 必须为数组'})
            declared_numbers = []
        for num in declared_numbers:
            num_str = str(num).replace(',', '').strip()
            if not num_str:
                continue
            if not _token_in_text(_number_variants(num_str), quote):
                errors.append({'code': 'declared_number_not_in_quote', 'location': loc + '.numbers', 'message': f'证据卡 {cid} 声明数字 {num} 未出现在原文摘录 quote 中'})

        for raw_num, canonical, is_pct in _extract_numbers(claim):
            variants = _number_variants(canonical, is_pct)
            in_quote = _token_in_text(variants, quote)
            in_declared = any(_token_in_text(variants, str(n)) and _token_in_text(variants, quote) for n in declared_numbers)
            if not (in_quote or in_declared):
                errors.append({
                    'code': 'claim_number_not_in_quote',
                    'location': loc + '.claim',
                    'message': f'证据卡 {cid} 的断言数字 "{raw_num}{"%" if is_pct else ""}" 未在原文摘录中出现',
                })

    # Cross-check references in plan if supplied.
    referenced_ids = set()
    if plan is not None and isinstance(plan.get('lessons'), list):
        for li, lesson in enumerate(plan['lessons']):
            for si, sec in enumerate(lesson.get('sections', []) or []):
                for field in ('body', 'example'):
                    val = sec.get(field)
                    if isinstance(val, str):
                        for match in re.finditer(r'\[\[([A-Za-z0-9_.-]+)\]\]', val):
                            ev_id = match.group(1)
                            referenced_ids.add(ev_id)
                            if ev_id not in cards_by_id:
                                errors.append({
                                    'code': 'unknown_evidence_ref',
                                    'location': f'$.lessons[{li}].sections[{si}].{field}',
                                    'message': f'引用了不存在的证据卡 [[{ev_id}]]',
                                })
                for ci, claim in enumerate(sec.get('claims', []) or []):
                    if not isinstance(claim, dict) or claim.get('illustrative'):
                        continue
                    for ev_id in claim.get('evidence', []) or []:
                        referenced_ids.add(ev_id)
                        if ev_id not in cards_by_id:
                            errors.append({
                                'code': 'unknown_evidence_ref',
                                'location': f'$.lessons[{li}].sections[{si}].claims[{ci}]',
                                'message': f'claim 引用了不存在的证据卡 {ev_id}',
                            })

    return {
        'passed': not errors,
        'errors': errors,
        'warnings': warnings,
        'stats': {
            'cards': len(cards_by_id),
            'quotes_substring_verified': verified_quotes,
            'plan_references': len(referenced_ids),
        },
    }


def main():
    parser = argparse.ArgumentParser(description='Verify evidence cards and citations.')
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--sources-root', type=Path)
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        evidence = json.loads(args.evidence.read_text(encoding='utf-8'))
        plan = json.loads(args.plan.read_text(encoding='utf-8')) if args.plan else None
        report = check_evidence(evidence, plan=plan, sources_root=args.sources_root, cache_dir=args.cache_dir)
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
