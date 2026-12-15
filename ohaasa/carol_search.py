"""Ad-hoc read-only Christmas carol reel music lookup.

Used only while the Check reel music workflow is running, so the search results
can be collected without editing the workflow file itself. Never publishes.
"""
import json
import os
import re
from urllib.parse import urlparse

import requests

QUERIES = ('christmas', 'carol', 'xmas', 'holiday', 'jingle', 'winter')
LIMIT = 25
PROBE_PER_QUERY = 3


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


def _probe(url):
    """Ranged fetch straight from the CDN (no Instagram auth header) to see if
    the signed download_url is still served when the job is fresh."""
    try:
        response = requests.get(url, headers={'Range': 'bytes=0-65535',
                                             'User-Agent': 'Mozilla/5.0'},
                                timeout=(15, 60), stream=False)
        return {'http': response.status_code,
                'bytes': len(response.content or b''),
                'content_type': _safe(response.headers.get('Content-Type')),
                'content_range': _safe(response.headers.get('Content-Range'))}
    except Exception as exc:  # noqa: BLE001 - report, never abort the sweep
        return {'http': None, 'error': type(exc).__name__}


def _duration_ms(row):
    raw = row.get('duration_in_ms')
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def run(api, queries=QUERIES, limit=LIMIT):
    report = {'queries': list(queries), 'limit': limit, 'results': [], 'errors': []}
    summary = ['', '# Christmas carol reel music candidates', '',
               'Read-only `GET /ig_audio` sweep for @daily_ohaasa. No media created or published.']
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
            tracks.append({'title': _safe(row.get('title')),
                           'artist': _safe(row.get('display_artist')),
                           'audio_id': _safe(row.get('audio_id')),
                           'duration_ms': _duration_ms(row),
                           'preview_link': _preview(row),
                           'download_url': str(row.get('download_url') or '')})
        probe = []
        for track in tracks:
            if len(probe) >= PROBE_PER_QUERY or not track['download_url']:
                continue
            outcome = _probe(track['download_url'])
            outcome.update({'audio_id': track['audio_id'], 'title': track['title']})
            probe.append(outcome)
            print('PROBE ' + query + ' ' + track['audio_id'] + ' ' + json.dumps(outcome, ensure_ascii=False))
        report['results'].append({'query': query, 'total': len(rows), 'tracks': tracks, 'probe': probe})
        print('Search ' + query + ': ' + str(len(rows)) + ' results')
    seen = {}
    for group in report['results']:
        for track in group['tracks']:
            key = track['audio_id'] or (track['title'] + '|' + track['artist'])
            entry = seen.setdefault(key, {'track': track, 'queries': []})
            if group['query'] not in entry['queries']:
                entry['queries'].append(group['query'])
    report['unique_count'] = len(seen)
    report['ownership'] = [dict(v['track'], queries=v['queries']) for v in seen.values()]
    summary.extend(['', '## Summary', '- Queries: ' + ', '.join(queries),
                    '- Unique tracks: ' + str(report['unique_count'])])
    for group in report['results']:
        summary.append('- ' + group['query'] + ': ' + str(group['total']) + ' results')
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a', encoding='utf-8') as f:
            f.write('\n'.join(summary) + '\n')
    print('CAROL_CANDIDATES_JSON_BEGIN')
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print('CAROL_CANDIDATES_JSON_END')
    return report
