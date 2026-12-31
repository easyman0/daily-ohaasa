"""Ad-hoc read-only New Year reel music lookup.

Runs only while the Check reel music workflow is active, so the search can be
collected without editing the workflow file itself. Never creates or publishes media.
"""
import json
import os
import re

QUERIES = ('new year', 'auld lang syne', 'morning', 'celebration', 'hopeful',
           'fresh', 'sunrise', 'january', 'beginning', 'bright')
LIMIT = 50


def _safe(value):
    token = os.environ.get('IG_ACCESS_TOKEN') or ''
    user_id = os.environ.get('IG_USER_ID') or ''
    value = str(value or '')
    if token:
        value = value.replace(token, '[redacted]')
    if user_id:
        value = value.replace(user_id, '[account]')
    return re.sub(r'[\r\n|<>]', ' ', value)[:250]


def _duration_ms(row):
    raw = row.get('duration_in_ms')
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def run(api, queries=QUERIES, limit=LIMIT):
    report = {'queries': list(queries), 'limit': limit, 'results': [], 'errors': []}
    summary = ['', '# New Year reel BGM lookup', '',
               'Read-only `GET /ig_audio` lookup for @daily_ohaasa. No media created or published.']
    for query in queries:
        response = api.session.get(api.base + '/ig_audio',
                                   params={'audio_type': 'music', 'user_id': api.user_id,
                                           'search_query': query}, timeout=(15, 60))
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if not response.ok:
            error = payload.get('error', {}) if isinstance(payload, dict) else {}
            detail = {k: _safe(error.get(k)) for k in ('code', 'error_subcode', 'type', 'message')}
            line = 'Lookup failed for ' + query + ': HTTP ' + str(response.status_code) + ' ' + json.dumps(detail, ensure_ascii=False)
            print(line, flush=True)
            report['errors'].append({'query': query, 'http': response.status_code, 'detail': detail})
            continue
        rows = payload.get('audio', payload.get('data', []))
        if not isinstance(rows, list):
            report['errors'].append({'query': query, 'detail': 'unexpected format'})
            continue
        tracks = []
        for row in rows[:limit]:
            tracks.append({'title': _safe(row.get('title')),
                           'artist': _safe(row.get('display_artist')),
                           'audio_id': _safe(row.get('audio_id')),
                           'duration_ms': _duration_ms(row),
                           'preview_link': _safe(row.get('on_platform_audio_preview_link') or ''),
                           'download_url': str(row.get('download_url') or '')})
        report['results'].append({'query': query, 'total': len(rows), 'tracks': tracks})
        print('Search ' + query + ': ' + str(len(rows)) + ' results', flush=True)
        summary.extend(['', '## ' + query + ' (' + str(len(rows)) + ')',
                        '|Title|Artist|Audio ID|Duration|', '|---|---|---|---|'])
        for track in tracks:
            seconds = ('%d.%03d' % divmod(track['duration_ms'], 1000)) if track['duration_ms'] else ''
            summary.append('|' + '|'.join(_safe(v) for v in (track['title'], track['artist'],
                                                             track['audio_id'], seconds)) + '|')
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a', encoding='utf-8') as f:
            f.write('\n'.join(summary) + '\n')
    print('BGM_LOOKUP_JSON_BEGIN')
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print('BGM_LOOKUP_JSON_END')
    return report
