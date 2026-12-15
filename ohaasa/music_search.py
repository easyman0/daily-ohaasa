"""Ad-hoc read-only reel music lookup.

Used only while the Check reel music workflow is running, so the search results
can be collected without editing the workflow file itself. Never publishes.
"""
import json
import os
import re
from urllib.parse import urlparse

DEFAULT_QUERIES = ('upbeat', 'happy', 'pop', 'dance', 'funk', 'energetic', 'edm', 'party')


def _safe(value):
    token = os.environ.get('IG_ACCESS_TOKEN') or ''
    user_id = os.environ.get('IG_USER_ID') or ''
    value = str(value or '')
    if token:
        value = value.replace(token, '[redacted]')
    if user_id:
        value = value.replace(user_id, '[account]')
    return re.sub(r'[\r\n|<>]', ' ', value)[:250]


def _preview(row):
    link = row.get('on_platform_audio_preview_link') or ''
    parsed = urlparse(link)
    if parsed.scheme == 'https' and parsed.hostname in ('www.instagram.com', 'instagram.com'):
        return 'https://www.instagram.com' + parsed.path
    return ''


def _verify(api, audio_id):
    try:
        response = api.session.get(api.base + '/' + audio_id,
                                   params={'fields': 'id,title,display_artist,audio_type,duration_in_ms'},
                                   timeout=(15, 60))
    except Exception as exc:  # noqa: BLE001 - report, never abort the sweep
        return {'ok': False, 'error': type(exc).__name__}
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not response.ok:
        error = payload.get('error', {}) or {}
        return {'ok': False, 'http': response.status_code,
                'code': _safe(error.get('code')), 'message': _safe(error.get('message'))}
    return {'ok': bool(payload.get('id')), 'http': response.status_code,
            'title': _safe(payload.get('title')), 'artist': _safe(payload.get('display_artist')),
            'audio_type': _safe(payload.get('audio_type'))}


def run(api, queries=DEFAULT_QUERIES, limit=25):
    report = {'queries': list(queries), 'limit': limit, 'results': [], 'errors': []}
    summary = ['', '# Upbeat reel music candidates', '']
    for query in queries:
        response = api.session.get(api.base + '/ig_audio',
                                   params={'audio_type': 'music', 'user_id': api.user_id,
                                           'search_query': query}, timeout=(15, 60))
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if not response.ok:
            error = payload.get('error', {}) or {}
            detail = {k: _safe(error.get(k)) for k in ('code', 'error_subcode', 'type', 'message')}
            line = 'Music lookup failed for ' + query + ': HTTP ' + str(response.status_code) + ' ' + json.dumps(detail)
            print(line)
            summary.append(line)
            report['errors'].append({'query': query, 'status': response.status_code, 'detail': detail})
            continue
        rows = payload.get('audio', payload.get('data', []))
        if not isinstance(rows, list):
            raise ValueError('Unexpected music result format')
        tracks = []
        for row in rows[:limit]:
            tracks.append({'title': _safe(row.get('title')), 'artist': _safe(row.get('display_artist')),
                           'audio_id': _safe(row.get('audio_id')), 'preview_link': _preview(row),
                           'duration_ms': row.get('duration_in_ms'),
                           'raw': {k: _safe(v) for k, v in row.items()}})
        report['results'].append({'query': query, 'total': len(rows), 'tracks': tracks})
        print('Search ' + query + ': ' + str(len(rows)) + ' results')
    seen = {}
    for group in report['results']:
        for track in group['tracks']:
            key = track['audio_id'] or track['title'] + '|' + track['artist']
            entry = seen.setdefault(key, {'track': track, 'queries': []})
            if group['query'] not in entry['queries']:
                entry['queries'].append(group['query'])
    report['unique_count'] = len(seen)
    report['duplicates'] = [{'audio_id': v['track']['audio_id'], 'title': v['track']['title'],
                             'artist': v['track']['artist'], 'queries': v['queries']}
                            for v in seen.values() if len(v['queries']) > 1]
    report['without_preview'] = [{'audio_id': v['track']['audio_id'], 'title': v['track']['title'],
                                  'artist': v['track']['artist'], 'queries': v['queries']}
                                 for v in seen.values() if not v['track']['preview_link']]
    verify = {}
    for key, value in seen.items():
        verify[value['track']['audio_id'] or key] = _verify(api, value['track']['audio_id'])
    report['verify'] = verify
    report['verify_failed'] = {k: v for k, v in verify.items() if not v.get('ok')}
    summary.extend(['', '## Summary', '- Unique tracks: ' + str(report['unique_count']),
                    '- Duplicates across keywords: ' + str(len(report['duplicates'])),
                    '- Without Instagram preview link: ' + str(len(report['without_preview'])),
                    '- Audio nodes not readable: ' + str(len(report['verify_failed']))])
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a', encoding='utf-8') as f:
            f.write('\n'.join(summary) + '\n')
    print('MUSIC_CANDIDATES_JSON_BEGIN')
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print('MUSIC_CANDIDATES_JSON_END')
    return report
