#!/usr/bin/env python3
"""Optional Outlook calendar integration: Outlook-ready ICS export and Microsoft Graph sync."""

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

from build_learning_site import fold_ics_line, ics_escape, local_start, study_dates
from timezone_support import resolve_timezone
from validate_plan import load_validated, validate_plan

GRAPH_BASE = 'https://graph.microsoft.com/v1.0'


def _practice_summary(lesson):
    practice = lesson.get('practice', '完成本课知识检查')
    if isinstance(practice, dict):
        return practice.get('prompt') or practice.get('task') or '完成本课知识检查'
    return str(practice)


def build_outlook_events(data, base_url=None, reminder_minutes=15, start_date_override=None, study_time_override=None):
    """Build normalized Outlook calendar event descriptors for every lesson."""
    if type(reminder_minutes) is not int or reminder_minutes < 0 or reminder_minutes > 1440:
        raise ValueError('reminder_minutes 必须是 0 至 1440 的整数')

    plan = copy.deepcopy(data)
    course = plan['course']
    if start_date_override:
        course['start_date'] = start_date_override
    if study_time_override:
        course['study_time'] = study_time_override
    errors = validate_plan(plan)
    if errors:
        raise ValueError('\n'.join(errors))
    if not course.get('study_time'):
        raise ValueError('同步到 Outlook 需要明确的 study_time（HH:MM）或传入 --study-time')

    dates = study_dates(course)
    zone = resolve_timezone(course['timezone'])

    clean_base = None
    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise ValueError('base_url 必须是有效的 http(s) 链接')
        clean_base = base_url.split('#', 1)[0]

    events = []
    for lesson, date in zip(plan['lessons'], dates):
        start_local = local_start(date, course['study_time'], zone)
        end_local = start_local + dt.timedelta(minutes=course['daily_minutes'])
        start_utc = start_local.astimezone(dt.timezone.utc)
        end_utc = end_local.astimezone(dt.timezone.utc)
        tx_id = hashlib.sha256(
            f"{course['id']}|{lesson['id']}|{date.isoformat()}".encode('utf-8')
        ).hexdigest()[:32]
        ktp_tag = f"[KTP:{course['id']}:{lesson['id']}]"
        acts = '\n'.join(f"- {a['kind']}：{a['minutes']} 分钟" for a in lesson['activities'])
        link_line = f"\n课程直达：{clean_base}#day-{lesson['day']}" if clean_base else ''
        description = (
            f"{ktp_tag}\n"
            f"学习目标：{'；'.join(lesson['objectives'])}\n"
            f"时间安排：\n{acts}\n"
            f"练习：{_practice_summary(lesson)}"
            f"{link_line}"
        )
        events.append({
            'day': lesson['day'],
            'lesson_id': lesson['id'],
            'subject': f"[KTP] D{lesson['day']:03d} {lesson['title']}",
            'uid': f"{tx_id}@knowledge-to-plan",
            'transaction_id': tx_id,
            'ktp_tag': ktp_tag,
            'timezone': course['timezone'],
            'start_local_iso': start_local.isoformat(),
            'end_local_iso': end_local.isoformat(),
            'start_utc': start_utc,
            'end_utc': end_utc,
            'description': description,
            'reminder_minutes': reminder_minutes,
        })
    return events


def make_outlook_ics(data, base_url=None, reminder_minutes=15, start_date_override=None, study_time_override=None):
    """Generate an Outlook-compatible ICS file with METHOD:PUBLISH and VALARM."""
    events = build_outlook_events(
        data,
        base_url=base_url,
        reminder_minutes=reminder_minutes,
        start_date_override=start_date_override,
        study_time_override=study_time_override,
    )
    course = data['course']
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//KnowledgeToPlan//Outlook Learning Schedule//ZH-CN',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        'X-WR-CALNAME:' + ics_escape(course['title']),
        'X-WR-TIMEZONE:' + ics_escape(course['timezone']),
    ]
    for ev in events:
        lines.extend([
            'BEGIN:VEVENT',
            'UID:' + ev['uid'],
            'DTSTAMP:' + stamp,
            'DTSTART:' + ev['start_utc'].strftime('%Y%m%dT%H%M%SZ'),
            'DTEND:' + ev['end_utc'].strftime('%Y%m%dT%H%M%SZ'),
            'SUMMARY:' + ics_escape(ev['subject']),
            'DESCRIPTION:' + ics_escape(ev['description']),
            'CATEGORIES:KnowledgeToPlan',
            'STATUS:CONFIRMED',
            'TRANSP:OPAQUE',
            'X-MICROSOFT-CDO-BUSYSTATUS:BUSY',
        ])
        if ev['reminder_minutes'] > 0:
            lines.extend([
                'BEGIN:VALARM',
                'ACTION:DISPLAY',
                'DESCRIPTION:' + ics_escape(f"学习提醒：{ev['subject']}"),
                f"TRIGGER:-PT{ev['reminder_minutes']}M",
                'END:VALARM',
            ])
        lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(fold_ics_line(line) for line in lines) + '\r\n'


def _default_graph_request(method, url, token, payload=None):
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/json',
    }
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json; charset=utf-8'
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode('utf-8')
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')
        raise ValueError(f'Microsoft Graph API 返回 HTTP {exc.code}: {detail[:300]}') from exc
    except urllib.error.URLError as exc:
        raise ValueError(f'无法连接 Microsoft Graph API: {exc.reason}') from exc


def _parse_graph_dt(dt_obj):
    raw = (dt_obj or {}).get('dateTime', '')
    if not raw:
        return None
    if raw.endswith('Z'):
        raw = raw[:-1] + '+00:00'
    parsed = dt.datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        tz_name = (dt_obj or {}).get('timeZone')
        if tz_name and tz_name.upper() == 'UTC':
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        elif tz_name:
            try:
                parsed = parsed.replace(tzinfo=resolve_timezone(tz_name))
            except ValueError:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
        else:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def sync_to_outlook_graph(
    data,
    token,
    calendar_id=None,
    dry_run=False,
    check_conflicts=True,
    skip_conflicts=False,
    base_url=None,
    reminder_minutes=15,
    start_date_override=None,
    study_time_override=None,
    request_fn=None,
):
    """Sync learning plan events to Outlook via Microsoft Graph with pre-write dedupe & conflict check."""
    if not token or not isinstance(token, str) or not token.strip():
        raise ValueError('缺少 Microsoft Graph 访问令牌（请设置环境变量 OUTLOOK_ACCESS_TOKEN）')

    requester = request_fn or _default_graph_request
    events = build_outlook_events(
        data,
        base_url=base_url,
        reminder_minutes=reminder_minutes,
        start_date_override=start_date_override,
        study_time_override=study_time_override,
    )
    if not events:
        raise ValueError('没有可同步的课程事件')

    window_start = min(ev['start_utc'] for ev in events) - dt.timedelta(hours=1)
    window_end = max(ev['end_utc'] for ev in events) + dt.timedelta(hours=1)
    prefix = f"/me/calendars/{urllib.parse.quote(calendar_id)}" if calendar_id else '/me'
    query = urllib.parse.urlencode({
        'startDateTime': window_start.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'endDateTime': window_end.strftime('%Y-%m-%dT%H:%M:%SZ'),
        '$select': 'id,subject,start,end,showAs,transactionId,bodyPreview,webLink',
        '$top': '250',
    })
    view_resp = requester('GET', f'{GRAPH_BASE}{prefix}/calendarView?{query}', token)
    existing = view_resp.get('value', []) if isinstance(view_resp, dict) else []

    by_tx = {item.get('transactionId'): item for item in existing if item.get('transactionId')}
    results = []
    conflicts = []

    for ev in events:
        matched = by_tx.get(ev['transaction_id'])
        if not matched:
            matched = next(
                (
                    item for item in existing
                    if ev['ktp_tag'] in (item.get('bodyPreview') or '') or item.get('subject') == ev['subject']
                ),
                None,
            )
        if matched:
            results.append({
                'day': ev['day'],
                'lesson_id': ev['lesson_id'],
                'status': 'skipped_existing',
                'event_id': matched.get('id'),
                'web_link': matched.get('webLink'),
                'start': ev['start_local_iso'],
                'end': ev['end_local_iso'],
            })
            continue

        conflict_item = None
        if check_conflicts:
            for item in existing:
                if item.get('showAs') == 'free':
                    continue
                ex_start = _parse_graph_dt(item.get('start'))
                ex_end = _parse_graph_dt(item.get('end'))
                if ex_start and ex_end and ex_start < ev['end_utc'] and ex_end > ev['start_utc']:
                    conflict_item = {
                        'day': ev['day'],
                        'lesson_id': ev['lesson_id'],
                        'existing_subject': item.get('subject', '未命名日程'),
                        'existing_start': ex_start.isoformat(),
                        'existing_end': ex_end.isoformat(),
                    }
                    break
        if conflict_item:
            conflicts.append(conflict_item)
            results.append({
                'day': ev['day'],
                'lesson_id': ev['lesson_id'],
                'status': 'conflict_skipped' if skip_conflicts else 'conflict',
                'conflict': conflict_item,
                'start': ev['start_local_iso'],
                'end': ev['end_local_iso'],
            })
            continue

        if dry_run:
            results.append({
                'day': ev['day'],
                'lesson_id': ev['lesson_id'],
                'status': 'planned',
                'start': ev['start_local_iso'],
                'end': ev['end_local_iso'],
            })
            continue

        payload = {
            'subject': ev['subject'],
            'body': {'contentType': 'text', 'content': ev['description']},
            'start': {'dateTime': ev['start_utc'].strftime('%Y-%m-%dT%H:%M:%S'), 'timeZone': 'UTC'},
            'end': {'dateTime': ev['end_utc'].strftime('%Y-%m-%dT%H:%M:%S'), 'timeZone': 'UTC'},
            'showAs': 'busy',
            'isOnlineMeeting': False,
            'attendees': [],
            'categories': ['KnowledgeToPlan'],
            'transactionId': ev['transaction_id'],
            'isReminderOn': ev['reminder_minutes'] > 0,
            'reminderMinutesBeforeStart': ev['reminder_minutes'],
        }
        created = requester('POST', f'{GRAPH_BASE}{prefix}/events', token, payload)
        results.append({
            'day': ev['day'],
            'lesson_id': ev['lesson_id'],
            'status': 'created',
            'event_id': created.get('id'),
            'web_link': created.get('webLink'),
            'start': ev['start_local_iso'],
            'end': ev['end_local_iso'],
        })

    if conflicts and not skip_conflicts and not dry_run:
        summary = '; '.join(f"第{c['day']}天与「{c['existing_subject']}」冲突" for c in conflicts)
        raise ValueError(f'检测到 Outlook 日程冲突，已中止写入（可调整时段、使用 --dry-run 预览或传 --skip-conflicts）：{summary}')

    return {
        'schema_version': 1,
        'mode': 'graph',
        'dry_run': bool(dry_run),
        'course_id': data['course']['id'],
        'timezone': data['course']['timezone'],
        'total_lessons': len(events),
        'created': sum(1 for r in results if r['status'] == 'created'),
        'skipped_existing': sum(1 for r in results if r['status'] == 'skipped_existing'),
        'conflicts': conflicts,
        'events': results,
    }


def main():
    parser = argparse.ArgumentParser(description='Optional Outlook calendar sync (ICS or Microsoft Graph).')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--mode', choices=['ics', 'graph'], default='ics')
    parser.add_argument('--output', type=Path, help='输出 .ics 或同步回执 JSON 路径')
    parser.add_argument('--base-url', help='可选：已部署课程网址，用于在日历事件中附加 #day-N 深链接')
    parser.add_argument('--reminder-minutes', type=int, default=15)
    parser.add_argument('--start-date', help='覆盖课程 start_date (YYYY-MM-DD)')
    parser.add_argument('--study-time', help='覆盖课程 study_time (HH:MM)')
    parser.add_argument('--calendar-id', help='Graph 模式可选目标日历 ID')
    parser.add_argument('--token-env', default='OUTLOOK_ACCESS_TOKEN', help='Graph 模式读取令牌的环境变量名')
    parser.add_argument('--dry-run', action='store_true', help='Graph 模式仅预览不写入')
    parser.add_argument('--skip-conflicts', action='store_true', help='跳过冲突时段而不中止')
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    try:
        plan = load_validated(args.plan)
        if args.mode == 'ics':
            out = args.output or args.plan.parent / 'outlook-schedule.ics'
            if out.exists() and not args.overwrite:
                raise ValueError(f'输出已存在，请先检查或使用 --overwrite: {out}')
            ics_text = make_outlook_ics(
                plan,
                base_url=args.base_url,
                reminder_minutes=args.reminder_minutes,
                start_date_override=args.start_date,
                study_time_override=args.study_time,
            )
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(ics_text.encode('utf-8'))
            print(json.dumps({'synced': True, 'mode': 'ics', 'ics': str(out.resolve()), 'lessons': len(plan['lessons'])}, ensure_ascii=False))
            return 0

        token = os.environ.get(args.token_env, '')
        receipt = sync_to_outlook_graph(
            plan,
            token=token,
            calendar_id=args.calendar_id,
            dry_run=args.dry_run,
            check_conflicts=True,
            skip_conflicts=args.skip_conflicts,
            base_url=args.base_url,
            reminder_minutes=args.reminder_minutes,
            start_date_override=args.start_date,
            study_time_override=args.study_time,
        )
        if args.output:
            if args.output.exists() and not args.overwrite:
                raise ValueError(f'回执文件已存在，请先检查或使用 --overwrite: {args.output}')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'synced': True, **receipt}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'synced': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
