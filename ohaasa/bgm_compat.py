"""Ad-hoc reel-container compatibility test for the requested BGM candidates.

Runs only inside the Check reel music workflow. Creates unpublished Reel
containers with each candidate's audio_configuration (the same check
test-music.yml performs) using the most recent published reel video as the
source. No media_publish request is sent.
"""
import json
import os

from .github import GitHub
from .music import audio_configuration

CANDIDATES = (
    {'audio_id': '1872656819429080', 'title': 'Jingle Bells', 'artist': 'Brent Bourgeois'},
    {'audio_id': '620470841713271', 'title': 'Jingle Bells', 'artist': 'Mike Block (Producer)'},
    {'audio_id': '511954830986462', 'title': 'Jingle Bells', 'artist': 'Nick Gallant'},
    {'audio_id': '2948381228648170', 'title': 'Jingle Bells Piano', 'artist': 'Ella Joy Meir'},
    {'audio_id': '1938471246729354', 'title': 'Jingle Bells Disco (Instrumental)', 'artist': 'Oshi'},
)
SOURCE_DATE = '2026-12-15'


def _safe(value):
    for key in ('IG_ACCESS_TOKEN', 'IG_USER_ID'):
        secret = os.environ.get(key) or ''
        if secret:
            value = str(value).replace(secret, '[redacted]')
    return str(value)[:1000]


def run(api):
    github = GitHub()
    state, _ = github.read('.state/' + SOURCE_DATE + '.json')
    if state.get('reel', {}).get('status') != 'published' or not state.get('video'):
        print('COMPAT SKIPPED: no published reel in .state/' + SOURCE_DATE + '.json', flush=True)
        return None
    video = state['video']
    print('COMPAT source video: .state/' + SOURCE_DATE + '.json', flush=True)
    results = []
    for track in CANDIDATES:
        entry = dict(track, status='CREATED')
        try:
            container = api.create(media_type='REELS', video_url=video,
                                   share_to_feed='false',
                                   audio_configuration=audio_configuration(track))
            entry['container'] = container
            entry['status'] = api.wait(container)
        except RuntimeError as exc:
            entry['status'] = 'ERROR'
            entry['diagnostic'] = _safe(exc)
        results.append(entry)
        print('COMPAT ' + track['title'] + ' / ' + track['artist'] + ': ' + entry['status'], flush=True)
    print('BGM_COMPAT_JSON_BEGIN')
    print(json.dumps({'source': SOURCE_DATE, 'results': results}, ensure_ascii=False, indent=1))
    print('BGM_COMPAT_JSON_END')
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write('\n# Requested BGM container test\n\nSource reel: ' + SOURCE_DATE +
                    ' published video. No media_publish request sent.\n\n|Track|Artist|Audio ID|Status|\n|---|---|---|---|\n')
            for item in results:
                f.write('|%s|%s|%s|%s|\n' % (item['title'], item['artist'],
                                              item['audio_id'], item['status']))
    return results
