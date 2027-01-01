from datetime import date
import json
import re

import requests
from bs4 import BeautifulSoup

ABC = 'https://www.asahi.co.jp/data/ohaasa2020/horoscope.json'
GOGO = 'https://www.tv-asahi.co.jp/goodmorning/uranai/'
# Some runners receive HTTP 406 from the official GoGo page; this mirror carries the same
# テレビ朝日 ゴーゴー星占い content and is only used after the official URL fails.
GOGO_FALLBACK = 'https://todays-cat.net/tv/tv-asahi/'
SIGNS = ['양자리','황소자리','쌍둥이자리','게자리','사자자리','처녀자리',
         '천칭자리','전갈자리','사수자리','염소자리','물병자리','물고기자리']
JP = ['おひつじ座','おうし座','ふたご座','かに座','しし座','おとめ座',
      'てんびん座','さそり座','いて座','やぎ座','みずがめ座','うお座']


class NotReady(ValueError):
    """The official source has not published the target day yet."""


# The weekday Asahi TV JSON pauses over the New Year holiday, so the show's GoGo
# horoscope (usually weekends only) is used for these dates inclusive.
# From 2027-01-03 the normal weekday/weekend rule applies again.
GOGO_OVERRIDE_START = date(2026, 12, 30)
GOGO_OVERRIDE_END = date(2027, 1, 2)


def source_for(day):
    if GOGO_OVERRIDE_START <= day <= GOGO_OVERRIDE_END:
        return 'gogo'
    return 'gogo' if day.weekday() >= 5 else 'ohaasa'


def validate_rows(rows):
    if [r['rank'] for r in rows] != list(range(1, 13)):
        raise ValueError('Expected exactly ranks 1–12, without duplicates.')
    if set(r['sign'] for r in rows) != set(SIGNS):
        raise ValueError('Expected all twelve different zodiac signs.')
    for row in rows:
        if not row['body'].strip() or not row['item'].strip():
            raise ValueError('Missing horoscope or lucky hint.')
    return rows


def parse_abc(raw, day):
    data = json.loads(raw)
    records = [r for r in data if r.get('onair_date') == day.strftime('%Y%m%d')]
    if len(records) != 1:
        raise NotReady('ABC does not contain the requested date: ' + str(day))
    rows = []
    for r in records[0]['detail']:
        parts = r['horoscope_text'].split('\t')
        if len(parts) < 2:
            raise ValueError('ABC format changed; review the source.')
        rows.append(dict(rank=int(r['ranking_no']), sign=SIGNS[int(r['horoscope_st'])-1],
                         body=' '.join(p.strip() for p in parts[:-1] if p.strip()),
                         item=parts[-1].strip(), color=''))
    return validate_rows(sorted(rows, key=lambda r: r['rank']))


def parse_gogo(raw, day):
    soup = BeautifulSoup(raw, 'html.parser')
    heading = soup.select_one('.rank-area .ttl-area')
    if not heading:
        raise ValueError('GoGo date heading missing; markup may have changed.')
    match = re.search(r'(\d+)月(\d+)日[（(]([A-Za-z]+)', heading.get_text())
    if not match:
        raise ValueError('GoGo date format changed.')
    weekday = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][day.weekday()]
    if (int(match[1]), int(match[2]), match[3].lower()) != (day.month, day.day, weekday.lower()):
        raise NotReady('GoGo has not updated to ' + str(day))
    # This source prints month/day/weekday, not a year. Never relabel a historical fetch.
    rows = []
    for link in soup.select('.rank-box a'):
        rank_image = link.select_one('img.rank')
        rank_match = re.search(r'rank-(\d+)\.png', rank_image['src']) if rank_image else None
        name = link.select_one('span').get_text(strip=True)
        if not rank_match or name not in JP:
            raise ValueError('Unknown GoGo ranking entry.')
        block = soup.select_one(link['href'] + ' .read-area')
        if not block or not block.select_one('p.read'):
            raise ValueError('GoGo detail missing.')
        text = block.get_text(' ', strip=True)
        hints = re.search(r'ラッキーカラー\s*[：:]\s*(.*?)\s*幸運のカギ\s*[：:]\s*(.+)', text)
        if not hints:
            raise ValueError('GoGo lucky color/key missing.')
        rows.append(dict(rank=int(rank_match[1]), sign=SIGNS[JP.index(name)],
                         body=block.select_one('p.read').get_text(strip=True),
                         color=hints[1].strip(), item=hints[2].strip()))
    return validate_rows(rows)


def parse_gogo_fallback(raw, day):
    soup = BeautifulSoup(raw, 'html.parser')
    info = soup.select_one('.entry-card-info')
    match = re.search(r'(\d{4})\.(\d{1,2})\.(\d{1,2})', info.get_text(' ', strip=True)) if info else None
    if not match:
        raise ValueError('GoGo fallback date missing; markup may have changed.')
    if date(int(match[1]), int(match[2]), int(match[3])) != day:
        raise NotReady('GoGo fallback has not updated to ' + str(day))
    rows = []
    for wrap in soup.select('.neko-wrap'):
        badge = wrap.select_one('.neko-rank-badge')
        title = wrap.select_one('.neko-site-title')
        main = wrap.select_one('.neko-main-card')
        word = main.select_one('.neko-word') if main else None
        label = main.select_one('.neko-section-label') if main else None
        if not badge or not title or not word or not word.get_text(strip=True) or not label or 'コメント' not in label.get_text():
            raise ValueError('GoGo fallback detail missing.')
        rank = badge.get_text(strip=True)
        name = next((sign for sign in JP if sign in title.get_text()), None)
        if not rank.isdigit() or name is None:
            raise ValueError('Unknown GoGo fallback ranking entry.')
        hints = {}
        for item in wrap.select('.neko-lucky-item'):
            parts = [p.strip() for p in item.get_text('|', strip=True).split('|') if p.strip()]
            if len(parts) != 2:
                raise ValueError('GoGo fallback lucky hint format changed.')
            if 'ラッキーカラー' in parts[0]:
                hints['color'] = parts[1]
            elif '幸運のカギ' in parts[0]:
                hints['item'] = parts[1]
        if not hints.get('color') or not hints.get('item'):
            raise ValueError('GoGo fallback lucky color/key missing.')
        rows.append(dict(rank=int(rank), sign=SIGNS[JP.index(name)],
                         body=word.get_text(strip=True), color=hints['color'], item=hints['item']))
    return validate_rows(sorted(rows, key=lambda r: r['rank']))


# One-day substitute for 2027-01-02 only: the show and its mirror had not published today's
# horoscope, so Mynavi News' 12-sign ranking is used for this date alone.
MYNAVI_TODAY = date(2027, 1, 2)
MYNAVI_URL = 'https://news.mynavi.jp/article/20270102-5504039/'


def parse_mynavi(pages, day):
    soup = BeautifulSoup(pages[0], 'html.parser')
    heading = soup.select_one('h1.articleHeader_title')
    match = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日の運勢', heading.get_text() if heading else '')
    if not match:
        raise ValueError('Mynavi date heading missing; markup may have changed.')
    if date(int(match[1]), int(match[2]), int(match[3])) != day:
        raise NotReady('Mynavi has not published ' + str(day))
    rows = []
    for raw in pages:
        page = BeautifulSoup(raw, 'html.parser')
        for entry in page.select('div.article-body h2'):
            found = re.match(r'<(\d+)位>\s*([^\s（(]+座)', entry.get_text(strip=True))
            if not found or found[2] not in JP:
                raise ValueError('Unknown Mynavi ranking entry.')
            block = entry.find_next_sibling('ul')
            if not block:
                raise ValueError('Mynavi detail missing.')
            body = color = item = ''
            for li in block.select('li'):
                text = li.get_text(' ', strip=True)
                if text.startswith('総合運'):
                    body = re.sub(r'^総合運[：:]\s*[☆★\s]*', '', text).strip()
                elif text.startswith('ラッキーカラー'):
                    color = re.split(r'[：:]', text, 1)[1].strip()
                elif text.startswith('ラッキーアイテム'):
                    item = re.split(r'[：:]', text, 1)[1].strip()
            if not body or not color or not item:
                raise ValueError('Mynavi horoscope or lucky hints missing.')
            rows.append(dict(rank=int(found[1]), sign=SIGNS[JP.index(found[2])],
                             body=body, color=color, item=item))
    return validate_rows(sorted(rows, key=lambda r: r['rank']))


def _get(url):
    return requests.get(url, timeout=(15, 45), headers={'User-Agent':'daily-ohaasa/1.0', 'Cache-Control':'no-cache'})


def fetch(day, source=None):
    source = source or source_for(day)
    if day == MYNAVI_TODAY:
        pages = []
        for url in (MYNAVI_URL, MYNAVI_URL + '2'):
            r = _get(url)
            if r.status_code != 200 or not r.content:
                raise RuntimeError(f'Mynavi source request failed ({r.status_code}).')
            pages.append(r.content.decode('utf-8-sig'))
        return dict(date=day.isoformat(), source=source, source_url=MYNAVI_URL,
                    rows=parse_mynavi(pages, day))
    if source == 'ohaasa':
        url = ABC
        r = _get(url)
        if r.status_code != 200 or not r.content:
            raise RuntimeError(f'Official source request failed ({r.status_code}).')
        raw = r.content.decode('utf-8-sig')
        return dict(date=day.isoformat(), source=source, source_url=url, rows=parse_abc(raw, day))
    # Weekend GoGo: try the official page first, then the verified mirror if it is blocked.
    try:
        r = _get(GOGO)
        if r.status_code == 200 and r.content:
            try:
                rows = parse_gogo(r.content.decode('utf-8-sig'), day)
                return dict(date=day.isoformat(), source=source, source_url=GOGO, rows=rows)
            except NotReady:
                raise
            except ValueError:
                pass  # A block page or changed markup: try the mirror before giving up.
    except requests.RequestException:
        pass
    r = _get(GOGO_FALLBACK)
    if r.status_code != 200 or not r.content:
        raise RuntimeError(f'GoGo source and fallback request failed ({r.status_code}).')
    raw = r.content.decode('utf-8-sig')
    rows = parse_gogo_fallback(raw, day)
    return dict(date=day.isoformat(), source=source, source_url=GOGO_FALLBACK, rows=rows)
