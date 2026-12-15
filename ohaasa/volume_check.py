"""Ad-hoc reel-container check for the new audio_volume level.

Runs only inside the Check reel music workflow. Creates one unpublished Reel
container with the current TRACKS[0] and audio_configuration() from
ohaasa/music.py, using the last published reel video as the source.
No media_publish request is sent.
"""
import json

SOURCE_VIDEO = ('https://github.com/easyman0/daily-ohaasa/releases/download/'
                'daily-2026-12-15/reel.mp4')

from .music import TRACKS, audio_configuration


def run(api):
    track = dict(TRACKS[0])
    config = audio_configuration(track)
    print('VOLUME TEST config: ' + config, flush=True)
    result = dict(track, config=config, status='CREATED')
    try:
        container = api.create(media_type='REELS', video_url=SOURCE_VIDEO,
                               share_to_feed='false', audio_configuration=config)
        result['container'] = container
        result['status'] = api.wait(container)
    except RuntimeError as exc:
        result['status'] = 'ERROR'
        result['diagnostic'] = str(exc)[:1000]
    print('VOLUME TEST ' + track['title'] + ': ' + result['status'], flush=True)
    print('VOLUME_TEST_JSON_BEGIN')
    print(json.dumps(result, ensure_ascii=False, indent=1))
    print('VOLUME_TEST_JSON_END')
    return result
