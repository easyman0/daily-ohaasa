import copy
from datetime import date,datetime,timezone
import json
import unittest
import os
from unittest.mock import patch, Mock

from ohaasa.sources import parse_abc,parse_gogo,parse_gogo_fallback,fetch,source_for,NotReady,SIGNS,JP,GOGO,GOGO_FALLBACK
from ohaasa.translate import validate_translation, translate, _generate, _generate_openai
from ohaasa.instagram import publish_kind, active_token, Instagram
from ohaasa.main import publish_window


def abc_fixture():
    return [{'onair_date':'20261106','detail':[
        {'ranking_no':str(i),'horoscope_st':f'{i:02}',
         'horoscope_text':'本文\t助言\t\t\t青色'} for i in range(1,13)]}]


def gogo_fixture():
    ranks=''.join(f'<a href="#s{i}"><img class="rank" src="images/rank-{i+1}.png"><span>{name}</span></a>' for i,name in enumerate(JP))
    details=''.join(f'<div id="s{i}"><div class="read-area"><p class="read">助言</p><span>ラッキーカラー</span>：青<br><span>幸運のカギ</span>：カフェ</div></div>' for i in range(12))
    return '<div class="rank-area"><p class="ttl-area">11月7日（Sat）の占い</p></div><ul class="rank-box">'+ranks+'</ul>'+details


def gogo_fallback_fixture(day=date(2026,12,19)):
    blocks=''.join(
        f'<div class="neko-wrap"><div class="neko-header color-{i+1}">'
        f'<div class="neko-rank-badge">{i+1}</div>'
        f'<div class="neko-site-title">📺 &nbsp;{name}</div></div>'
        f'<div class="neko-body nb-{i+1}"><div class="neko-main-card">'
        f'<p class="neko-section-label">💬 コメント</p>'
        f'<p class="neko-word">助言{i+1}</p></div>'
        f'<div class="neko-lucky-row">'
        f'<div class="neko-lucky-item"><span class="neko-lucky-label">🎨 ラッキーカラー</span>青</div>'
        f'<div class="neko-lucky-item"><span class="neko-lucky-label">🗝 幸運のカギ</span>カフェ</div>'
        f'</div></div></div>' for i,name in enumerate(JP))
    return ('<div class="entry-card-info"><span><span class="fa fa-clock-o"></span>'
            + day.strftime('%Y.%m.%d') + ' 05:12更新</span></div>' + blocks)


class Sources(unittest.TestCase):
    def test_weekend_and_kst(self):
        self.assertEqual(source_for(date(2026,11,6)),'ohaasa')
        self.assertEqual(source_for(date(2026,11,7)),'gogo')
        self.assertEqual(source_for(date(2026,11,8)),'gogo')
        self.assertTrue(publish_window(datetime(2026,11,6,21,0,tzinfo=timezone.utc)))
        self.assertFalse(publish_window(datetime(2026,11,6,20,59,tzinfo=timezone.utc)))
        self.assertTrue(publish_window(datetime(2026,11,6,22,30,tzinfo=timezone.utc)))
        self.assertTrue(publish_window(datetime(2026,11,6,22,59,tzinfo=timezone.utc)))
        self.assertFalse(publish_window(datetime(2026,11,6,23,0,tzinfo=timezone.utc)))

    def test_year_end_hiatus_uses_gogo_source(self):
        self.assertEqual(source_for(date(2026,12,29)),'ohaasa')
        self.assertEqual(source_for(date(2026,12,30)),'gogo')
        self.assertEqual(source_for(date(2026,12,31)),'gogo')
        self.assertEqual(source_for(date(2027,1,1)),'gogo')
        self.assertEqual(source_for(date(2027,1,2)),'gogo')
        # The normal weekday/weekend rule resumes after the hiatus.
        self.assertEqual(source_for(date(2027,1,3)),'gogo')
        self.assertEqual(source_for(date(2027,1,4)),'ohaasa')

    def test_stale_abc(self):
        with self.assertRaises(NotReady): parse_abc(json.dumps(abc_fixture()),date(2026,11,7))

    def test_duplicate_ranking(self):
        data=abc_fixture();data[0]['detail'][1]['ranking_no']='1'
        with self.assertRaises(ValueError): parse_abc(json.dumps(data),date(2026,11,6))

    def test_all_signs_and_hints(self):
        rows=parse_abc(json.dumps(abc_fixture()),date(2026,11,6))
        self.assertEqual(rows[0]['item'],'青色')
        self.assertEqual(rows[0]['body'],'本文 助言')
        self.assertEqual(len(rows),12)

    def test_gogo_date_and_hint(self):
        rows=parse_gogo(gogo_fixture(),date(2026,11,7))
        self.assertEqual(rows[0]['color'],'青')
        self.assertEqual(rows[0]['item'],'カフェ')
        with self.assertRaises(NotReady): parse_gogo(gogo_fixture(),date(2026,11,8))

    def test_gogo_missing_hint(self):
        with self.assertRaises(ValueError): parse_gogo(gogo_fixture().replace('幸運のカギ','changed'),date(2026,11,7))

    def test_gogo_fallback_mirror_date_and_hints(self):
        rows=parse_gogo_fallback(gogo_fallback_fixture(),date(2026,12,19))
        self.assertEqual(len(rows),12)
        self.assertEqual(rows[0]['rank'],1)
        self.assertEqual(rows[0]['sign'],SIGNS[0])
        self.assertEqual(rows[0]['body'],'助言1')
        self.assertEqual(rows[0]['color'],'青')
        self.assertEqual(rows[0]['item'],'カフェ')
        self.assertEqual([r['rank'] for r in rows],list(range(1,13)))
        with self.assertRaises(NotReady): parse_gogo_fallback(gogo_fallback_fixture(),date(2026,12,18))
        with self.assertRaises(ValueError): parse_gogo_fallback(gogo_fallback_fixture().replace('幸運のカギ','changed'),date(2026,12,19))
        with self.assertRaises(ValueError): parse_gogo_fallback(gogo_fallback_fixture().replace('コメント','changed'),date(2026,12,19))

    def test_weekend_fetch_falls_back_when_official_is_blocked(self):
        blocked=Mock(status_code=406,content=b'')
        mirror=Mock(status_code=200,content=gogo_fallback_fixture().encode('utf-8'))
        with patch('ohaasa.sources.requests.get',side_effect=[blocked,mirror]) as get:
            result=fetch(date(2026,12,19))
        self.assertEqual(result['source'],'gogo')
        self.assertEqual(result['source_url'],GOGO_FALLBACK)
        self.assertEqual(len(result['rows']),12)
        self.assertEqual(result['rows'][0]['item'],'カフェ')
        self.assertEqual([c.args[0] for c in get.call_args_list],[GOGO,GOGO_FALLBACK])

    def test_weekend_fetch_prefers_official_when_available(self):
        official=Mock(status_code=200,content=gogo_fixture().encode('utf-8'))
        with patch('ohaasa.sources.requests.get',return_value=official) as get:
            result=fetch(date(2026,11,7))
        self.assertEqual(result['source_url'],GOGO)
        self.assertEqual(len(result['rows']),12)
        get.assert_called_once()

    def test_weekend_fetch_fails_when_official_and_fallback_are_blocked(self):
        blocked=Mock(status_code=406,content=b'')
        with patch('ohaasa.sources.requests.get',side_effect=[blocked,blocked]):
            with self.assertRaises(RuntimeError): fetch(date(2026,12,19))

    def test_translation_cannot_change_rank(self):
        source={'source':'ohaasa','rows':parse_abc(json.dumps(abc_fixture()),date(2026,11,6))}
        translated={'rows':[{'rank':i+1,'sign':s,'lines':['좋은 하루예요.','차분히 지내요.'],'item':'파란색','color':''} for i,s in enumerate(SIGNS)]}
        validate_translation(translated,source)
        self.assertEqual(len(validate_translation(translated['rows'],source)['rows']),12)
        translated['rows'][0]['rank']=2
        with self.assertRaises(ValueError):validate_translation(translated,source)
        with self.assertRaises(ValueError):validate_translation(translated['rows'],source)

    def test_risotto_is_not_a_resort(self):
        source={'source':'ohaasa','rows':parse_abc(json.dumps(abc_fixture()),date(2026,11,6))}
        source['rows'][0]['item']='リゾット'
        translated={'rows':[{'rank':i+1,'sign':s,'lines':['좋은 하루예요.','차분히 지내요.'],'item':'리조트','color':''} for i,s in enumerate(SIGNS)]}
        result=validate_translation(translated,source)
        self.assertEqual(result['rows'][0]['item'],'리소토')
        self.assertEqual(result['rows'][1]['item'],'리조트')

    def test_mirror_water_color_is_sky_blue(self):
        source={'source':'gogo','rows':parse_gogo(gogo_fixture(),date(2026,11,7))}
        source['rows'][0].update(color='水',item='水')
        source['rows'][1]['color']='水色'
        data={'rows':[{'rank':i+1,'sign':s,'lines':['좋은 하루예요.','차분히 지내요.'],'item':'물','color':'물'} for i,s in enumerate(SIGNS)]}
        rows=validate_translation(data,source)['rows']
        self.assertEqual([r['color'] for r in rows[:3]],['하늘색','하늘색','물'])
        self.assertEqual(rows[0]['item'],'물')

    def test_untranslated_color_and_source_symbols_block_publication(self):
        source={'source':'gogo','rows':parse_gogo(gogo_fixture(),date(2026,11,7))}
        data={'rows':[{'rank':i+1,'sign':s,'lines':['좋은 하루예요.','차분히 지내요.'],'item':'카페','color':'파란색'} for i,s in enumerate(SIGNS)]}
        validate_translation(data,source)
        data['rows'][0]['color']='ブルー'
        with self.assertRaises(ValueError): validate_translation(data,source)
        data['rows'][0]['color']='파란색'
        data['rows'][0]['lines'][1]='함께하면 ◎'
        with self.assertRaises(ValueError): validate_translation(data,source)

    def test_only_reviewed_translation_is_returned(self):
        source={'source':'ohaasa','rows':parse_abc(json.dumps(abc_fixture()),date(2026,11,6))}
        draft={'rows':[{'rank':i+1,'sign':s,'lines':['좋은 하루예요.','차분히 지내요.'],'item':'잘못된 힌트','color':''} for i,s in enumerate(SIGNS)]}
        reviewed=copy.deepcopy(draft)
        for row in reviewed['rows']: row['item']='파란색'
        with patch.dict(os.environ, {'GEMINI_API_KEY':'test'}):
            with patch('ohaasa.translate._generate',side_effect=[draft,reviewed]) as generate:
                result=translate(source)
        self.assertEqual(result['rows'][0]['item'],'파란색')
        self.assertIn('ORIGINAL:',generate.call_args_list[1].args[0])
        reviewed['rows'][0]['rank']=2
        with patch.dict(os.environ, {'GEMINI_API_KEY':'test'}):
            with patch('ohaasa.translate._generate',side_effect=[draft,reviewed]):
                with self.assertRaises(ValueError): translate(source)


class Authentication(unittest.TestCase):
    def test_unified_token_never_uses_legacy_refresh_or_public_state(self):
        with patch.dict(os.environ, {'IG_LOGIN_MODE':'unified','IG_ACCESS_TOKEN':'test-secret'}, clear=True):
            github=Mock()
            with patch('ohaasa.instagram.requests.get') as refresh:
                self.assertEqual(active_token(github),'test-secret')
                refresh.assert_not_called()
            github.read.assert_not_called()
            github.save.assert_not_called()
            self.assertEqual(Instagram('test-secret','123').base,'https://graph.facebook.com/v27.0')

    def test_legacy_host_and_invalid_mode(self):
        with patch.dict(os.environ, {'IG_LOGIN_MODE':'instagram'}, clear=True):
            self.assertEqual(Instagram('test','123').base,'https://graph.instagram.com/v27.0')
        with patch.dict(os.environ, {'IG_LOGIN_MODE':'invalid'}, clear=True):
            with self.assertRaises(ValueError): Instagram('test','123')


class TranslationService(unittest.TestCase):
    def test_openai_complete_refusal_and_incomplete(self):
        response=Mock(status_code=200)
        response.json.return_value={'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'{"rows":[]}'}]}]}
        with patch('ohaasa.translate.requests.post',return_value=response) as post:
            self.assertEqual(_generate_openai('prompt','secret','model'),{'rows':[]})
            self.assertFalse(post.call_args.kwargs['json']['store'])
            response.json.return_value['status']='incomplete'
            with self.assertRaises(ValueError): _generate_openai('prompt','secret','model')
            response.json.return_value={'status':'completed','output':[{'type':'message','content':[{'type':'refusal','refusal':'no'}]}]}
            with self.assertRaises(ValueError): _generate_openai('prompt','secret','model')
        with patch('ohaasa.translate.requests.post',return_value=Mock(status_code=429)) as post:
            with self.assertRaises(RuntimeError): _generate_openai('prompt','secret','model')
            self.assertEqual(post.call_count,1)

    def test_transient_server_error_is_retried_but_auth_error_is_not(self):
        unavailable=Mock(status_code=503)
        success=Mock(status_code=200)
        success.json.return_value={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"rows":[]}'}]}}]}
        with patch('ohaasa.translate.requests.post',side_effect=[unavailable,success]) as post:
            with patch('ohaasa.translate.time.sleep'):
                self.assertEqual(_generate('prompt','secret','model'),{'rows':[]})
                self.assertEqual(post.call_count,2)
        with patch('ohaasa.translate.requests.post',return_value=Mock(status_code=403)) as post:
            with self.assertRaises(RuntimeError): _generate('prompt','secret','model')
            self.assertEqual(post.call_count,1)


class FakeAPI:
    def __init__(self):self.created=[];self.published=[];self.fail=False;self.current='FINISHED'
    def create(self,**data):self.created.append(data);return str(len(self.created))
    def wait(self,c):return 'FINISHED'
    def status(self,c):return self.current
    def publish(self,c):
        self.published.append(c)
        if self.fail:raise RuntimeError('Network disconnected after submission')
        return 'media-'+c


class Publishing(unittest.TestCase):
    def setUp(self):
        self.api=FakeAPI();self.saved=[]
        self.state={'images':['https://example.test/'+str(i)+'.jpg' for i in range(5)],
                    'video':'https://example.test/reel.mp4','captions':{'carousel':'card','reel':'reel'}}
    def save(self,s):self.saved.append(copy.deepcopy(s))

    def test_no_reposting_completed_carousel(self):
        publish_kind(self.api,self.state,'carousel',self.save)
        publish_kind(self.api,self.state,'carousel',self.save)
        publish_kind(self.api,self.state,'reel',self.save)
        self.assertEqual(len(self.api.published),2)
        self.assertEqual(len(self.api.created),7)

    def test_ambiguous_publish_never_retried(self):
        self.api.fail=True
        with self.assertRaises(RuntimeError):publish_kind(self.api,self.state,'carousel',self.save)
        self.assertTrue(self.saved[-1]['carousel']['attempted'])
        with self.assertRaises(RuntimeError):publish_kind(self.api,self.state,'carousel',self.save)
        self.assertEqual(len(self.api.published),1)
        self.api.current='PUBLISHED'
        publish_kind(self.api,self.state,'carousel',self.save)
        self.assertEqual(self.state['carousel']['status'],'published')
        self.assertEqual(len(self.api.published),1)

    def test_state_write_failure_stops_publish(self):
        self.state['carousel']={'container':'123'}
        def fail(_):raise RuntimeError('State storage failed')
        with self.assertRaises(RuntimeError):publish_kind(self.api,self.state,'carousel',fail)
        self.assertEqual(self.api.published,[])


if __name__=='__main__':unittest.main()
