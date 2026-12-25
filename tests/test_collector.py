"""Small synthetic fixtures: exercise failure modes, not third-party snapshots."""
import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect_events import parse_ikea, parse_opl, parse_schema_event, ages, make_event, merge_events, dedupe, validate_event, allowed_library, canonical, parse_510_rss, SOURCES, parse_alamedakids, library_page_url, collection_summary, collection_history, valid_history_snapshot

NOW=datetime(2026,11,4,20,tzinfo=timezone.utc)
IKEA={'id':'ikea','name':'IKEA Emeryville'}
OPL={'id':'opl','name':'Oakland Library','url':'https://oaklandlibrary.bibliocommons.com/v2/events'}

def ikea_fixture():
    return {'id':'sample','location':{'store':{'storeNo':'sto165','city':'Emeryville'}},'price':{'amount':0},'visibilityState':'ACTIVE',
            'eventDetails':{'en':{'eventName':'Holiday cookie decorating','eventDescription':'For ages 12 and under. Children with an adult.'}},
            'registrationSettings':{'registrationRequired':True},'loyaltyEvent':'IKEA_FAMILY_ONLY',
            'timeSlots':[{'startDate':'2026-11-28T12:00:00','endDate':'2026-11-28T13:00:00','visibilityState':'ACTIVE'},
                         {'startDate':'2026-11-29T12:00:00','endDate':'2026-11-29T13:00:00','visibilityState':'ACTIVE'}]}

def ikea_html(item):
    return '<script type="text/hydrate">'+json.dumps({'events':[item]})+'</script>'

class CollectTests(unittest.TestCase):
    def test_berkeley_library_branches_are_not_temescal(self):
        base={'city':'Berkeley','source':'Alameda Kids','url':'https://example.org/event'}
        for venue in ('West Branch – Meeting Room, 1125 University Ave., Berkeley',
                      'Tarea Hall Pittman South branch, 1901 Russell St., Berkeley',
                      '2940 Benvenue Avenue', '1170 The Alameda', '2090 Kittredge St'):
            with self.subTest(venue=venue):self.assertFalse(allowed_library({**base,'venue':venue}))
        self.assertTrue(allowed_library({**base,'venue':'Olive Branch Cafe'}))
        self.assertTrue(allowed_library({**base,'city':'Oakland','venue':'Temescal Branch'}))
    def test_history_preserves_prior_run_and_distinguishes_errors_from_zero(self):
        previous_source={'id':'ikea','name':'IKEA','mode':'automatic','state':'ok','count':12}
        previous={'generated_at':(NOW-timedelta(days=1)).isoformat(),'events':[{}]*12,'sources':[previous_source]}
        statuses=[{**previous_source,'state':'error','count':99},
                  {'id':'funcheap','name':'Funcheap','mode':'automatic','state':'ok','count':0},
                  {'id':'510','name':'510','mode':'automatic','kind':'articles','state':'not_run'},
                  {'id':'manual','name':'Manual','mode':'manual','state':'manual'}]
        history=collection_history(previous,statuses,8,NOW)
        self.assertEqual(len(history),2)
        self.assertEqual(history[0]['sources'][0]['count'],12)
        self.assertEqual([(s['state'],s['count'],s['unit']) for s in history[1]['sources']],
                         [('error',None,'events'),('ok',0,'events'),('not_run',None,'guides')])
        self.assertTrue(all(valid_history_snapshot(row) for row in history))

    def test_history_is_bounded_and_discards_bad_prior_entries(self):
        source={'id':'ikea','name':'IKEA','mode':'automatic','state':'ok','count':2}
        prior={'collection_history':[]}
        for day in range(35):
            prior['collection_history']=collection_history(prior,[source],2,NOW+timedelta(days=day))
        self.assertEqual(len(prior['collection_history']),30)
        prior['collection_history'].append({'bad':True})
        history=collection_history(prior,[source],2,NOW+timedelta(days=35))
        self.assertEqual(len(history),30)
        self.assertTrue(all(valid_history_snapshot(row) for row in history))

    def test_san_leandro_manor_library_is_not_a_temescal_event(self):
        event={'venue':'Manor Branch, 1241 Manor Blvd.','city':'San Leandro','source':'Local calendar','url':'https://example.org'}
        self.assertFalse(allowed_library(event))
        self.assertTrue(allowed_library({**event,'venue':'Olive Branch Cafe'}))

    def test_collection_summary_distinguishes_expiration_retention_and_aliases(self):
        template=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        def row(id, day='2026-11-28', checked=NOW):
            return {**copy.deepcopy(template),'id':id,'date':day,'checked_at':checked.isoformat()}
        previous=[row('same'),row('old-id'),row('expired','2026-11-03'),row('removed'),row('retained')]
        current=[row('same'),{**row('new-id'),'alternate_ids':['old-id']},row('retained',checked=NOW-timedelta(days=2)),row('added')]
        self.assertEqual(collection_summary(previous,current,NOW),{
            'previous_count':5,'current_count':4,'added':1,'removed_expired':1,
            'removed_other':1,'retained_unchecked':1})

    def test_collection_summary_empty_and_missing_checked_timestamp(self):
        event=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        result=collection_summary([event],[event],NOW)
        self.assertEqual(result['retained_unchecked'],1)
        self.assertEqual(collection_summary([],[],NOW)['added'],0)

    def test_rejects_rows_the_browser_cannot_render(self):
        event=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        for key in ('source','status','cat','desc','end','min','max'):
            bad=copy.deepcopy(event);del bad[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):validate_event(bad)
        for changes in ({'date':'20261107'},{'endDate':'20261107'},{'start':'9:00'},{'end':'9:30'},
                        {'endDate':event['date'],'end':event['start']}):
            bad=copy.deepcopy(event);bad.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):validate_event(bad)

    def test_ikea_multisession_ages_and_registration(self):
        events=parse_ikea(ikea_html(ikea_fixture()),IKEA)
        self.assertEqual([e['date'] for e in events],['2026-11-28','2026-11-29'])
        self.assertEqual((events[0]['min'],events[0]['max']),(0,12))
        self.assertNotEqual(events[0]['id'],events[1]['id'])
        self.assertIn('Family signup',events[0]['desc'])

    def test_wrong_store_does_not_leak_into_feed(self):
        item=ikea_fixture();item['location']['store']['storeNo']='sto999'
        with self.assertRaises(ValueError):parse_ikea(ikea_html(item),IKEA)

    def test_paid_ikea_is_excluded(self):
        item=ikea_fixture();item['price']['amount']=5
        self.assertEqual(parse_ikea(ikea_html(item),IKEA),[])

    def test_ikea_renamed_slug_preserves_each_exact_session_id(self):
        old=parse_ikea(ikea_html(ikea_fixture()),IKEA)
        root='https://www.ikea.com/us/en/stores/events/ikea-emeryville-ca/'
        uuid='1729f1f5-73f2-47fa-aeae-cb97da472638'
        for e in old:e['url']=root+'old-name--'+uuid+'/'
        fresh=copy.deepcopy(old)
        for i,e in enumerate(fresh):
            e.update(id='new-'+str(i),title='Gingerbread Elves and Trees decorating',url=root+'new-name--'+uuid+'/')
        merged=merge_events(old,[],fresh,NOW,full_sources={'ikea'})
        self.assertEqual({e['id'] for e in merged},{e['id'] for e in old})
        self.assertTrue(all(e['title']=='Gingerbread Elves and Trees decorating' for e in merged))

    def test_ikea_renamed_slug_does_not_guess_changed_sessions_or_query_ids(self):
        old=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        root='https://www.ikea.com/us/en/stores/events/ikea-emeryville-ca/'
        uuid='1729f1f5-73f2-47fa-aeae-cb97da472638'
        old['url']=root+'old-name--'+uuid+'/'
        for changes in [dict(start='14:00',end='15:00'),dict(date='2026-12-01'),
                        dict(url=root+'new-name--'+uuid+'/?session=other'),
                        dict(url=root+'new-name--11111111-1111-1111-1111-111111111111/')]:
            fresh=dict(old,id='new',title='Renamed activity',url=root+'new-name--'+uuid+'/')
            fresh.update(changes)
            merged=merge_events([old],[],[fresh],NOW,full_sources={'ikea'})
            self.assertEqual([e['id'] for e in merged],['new'])

    def test_ikea_renamed_slug_does_not_guess_ambiguous_prior_records(self):
        old=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        root='https://www.ikea.com/us/en/stores/events/ikea-emeryville-ca/'
        uuid='1729f1f5-73f2-47fa-aeae-cb97da472638'
        old['url']=root+'old-name--'+uuid+'/'
        fresh=dict(old,id='new',title='Renamed activity',url=root+'new-name--'+uuid+'/')
        merged=merge_events([old,dict(old,id='ambiguous')],[],[fresh],NOW,full_sources={'ikea'})
        self.assertEqual([e['id'] for e in merged],['new'])

    def test_ikea_membership_name_does_not_make_sales_workshop_family_activity(self):
        item=ikea_fixture()
        item['eventDetails']['en'].update(eventName='Kitchen Services Workshop',
            eventDescription='Plan the kitchen of your dreams with our specialists. Must be an IKEA Family member to register.')
        self.assertEqual(parse_ikea(ikea_html(item),IKEA),[])

    def test_ikea_membership_with_explicit_family_activity_is_kept(self):
        item=ikea_fixture()
        item['eventDetails']['en'].update(eventName='Gingerbread house decorating',
            eventDescription='Gather the entire family to decorate a house. One per IKEA Family membership.')
        self.assertEqual(len(parse_ikea(ikea_html(item),IKEA)),2)

    def test_ikea_all_ages_jar_craft_keeps_distinct_january_sessions(self):
        item=ikea_fixture()
        item['eventDetails']['en'].update(eventName='New Years Wishing Jar',
            eventDescription='IKEA Family members decorate a wishing jar and fold paper stars. This activity is for all ages.')
        item['timeSlots']=[{'startDate':day+'T13:00:00','endDate':day+'T14:00:00',
                            'visibilityState':'ACTIVE','registrationSettings':{'maxRegistrationCount':50},
                            'currentRegistrationCount':13,'registrationClosed':False}
                           for day in ('2027-01-02','2027-01-08')]
        events=parse_ikea(ikea_html(item),IKEA)
        self.assertEqual([(e['date'],e['start'],e['end']) for e in events],
                         [('2027-01-02','13:00','14:00'),('2027-01-08','13:00','14:00')])
        self.assertEqual(len({e['id'] for e in events}),2)
        self.assertTrue(all(e['status']=='Registration required' for e in events))
        self.assertTrue(all('IKEA Family signup required' in e['desc'] for e in events))
        item['timeSlots'][0]['currentRegistrationCount']=50
        item['timeSlots'][1]['registrationClosed']=True
        self.assertEqual([e['status'] for e in parse_ikea(ikea_html(item),IKEA)],
                         ['Full · check waitlist','Registration closed'])

    def test_ikea_jar_retail_display_and_adult_only_craft_are_excluded(self):
        item=ikea_fixture()
        item['eventDetails']['en'].update(eventName='IKEA Family jar sale',
            eventDescription='Decorated jar displays and star accessories on sale. Discounts for all ages.')
        self.assertEqual(parse_ikea(ikea_html(item),IKEA),[])
        item['eventDetails']['en']['eventDescription']='Decorate a jar and fold paper stars for all ages. Adults only.'
        self.assertEqual(parse_ikea(ikea_html(item),IKEA),[])

    def test_ikea_zero_cost_reservation_does_not_make_paid_buffet_free(self):
        item=ikea_fixture()
        item['eventDetails']['en'].update(
            eventName='Julbord Buffet - Tickets on sale now (in store)',
            eventDescription='Family holiday buffet. Tickets are $19.99 for adults / $9.99 for kids.')
        self.assertEqual(parse_ikea(ikea_html(item),IKEA),[])

    def test_ikea_free_craft_keeps_optional_paid_meal_separate(self):
        item=ikea_fixture()
        item['eventDetails']['en']['eventDescription']='Free cookie decorating for children. Optional dinner tickets are $19.99 for adults.'
        self.assertEqual(len(parse_ikea(ikea_html(item),IKEA)),2)

    def test_ikea_full_capacity_and_hidden_slot(self):
        item=ikea_fixture();item['timeSlots'][0].update(registrationSettings={'maxRegistrationCount':2},currentRegistrationCount=2)
        item['timeSlots'][1]['visibilityState']='CANCELLED'
        events=parse_ikea(ikea_html(item),IKEA)
        self.assertEqual(len(events),1);self.assertIn('Full',events[0]['status'])

    def test_missing_source_structure_fails_loudly(self):
        with self.assertRaises(ValueError):parse_ikea('<p>Blocked</p>',IKEA)
        with self.assertRaises(ValueError):parse_opl('<p>Blocked</p>',OPL)

    def test_schema_unknown_price_and_unknown_time_not_invented(self):
        obj={'name':'Kids craft','startDate':'2026-11-07T10:00:00-08:00','endDate':'2026-11-07T11:00:00-08:00',
             'url':'https://example.org/event','location':{'name':'Library','address':{'addressLocality':'Oakland','streetAddress':'1 Main'}}}
        source={'id':'funcheap','name':'Test source'}
        self.assertIsNone(parse_schema_event(obj,source))
        obj['offers']={'price':0};self.assertIsNotNone(parse_schema_event(obj,source))
        del obj['endDate'];self.assertIsNone(parse_schema_event(obj,source))

    def test_no_numeric_age_assumptions(self):
        self.assertEqual(ages('Family fun'),(None,None))
        self.assertEqual(ages('Ages 4–6'),(4,6))
        self.assertEqual(ages('Ages 4+'),(4,99))

    def test_failed_refresh_retains_recent_data_and_marks_stale(self):
        e=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0];e['checked_at']=(NOW-timedelta(days=8)).isoformat()
        merged=merge_events([e],[],[],NOW)
        self.assertEqual(len(merged),1);self.assertTrue(merged[0]['stale'])
        e['checked_at']=(NOW-timedelta(days=15)).isoformat()
        self.assertEqual(merge_events([e],[],[],NOW),[])

    def test_live_refresh_preserves_saved_card_id(self):
        e=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0];old=copy.deepcopy(e);old.update(id='ikea-cookies-28',source_id='curated',checked_at=NOW.isoformat())
        result=merge_events([], [old], [e],NOW)
        self.assertEqual(len(result),1);self.assertEqual(result[0]['id'],'ikea-cookies-28')
        self.assertEqual(result[0]['source_id'],'ikea')

    def test_verified_alias_preserves_saved_id_and_deduplicates(self):
        fresh=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0]
        old=copy.deepcopy(fresh)
        old.update(id='saved-card',source_id='curated',url='https://example.org/official/',
                   also_listed_at=[fresh['url']],checked_at=NOW.isoformat())
        result=merge_events([], [old], [fresh],NOW)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['id'],'saved-card')
        # A later session at the same URL remains a separate outing.
        later=copy.deepcopy(fresh);later.update(id='later',start='16:00',end='17:00')
        self.assertEqual(len(merge_events([], [old], [fresh,later],NOW)),2)

    def test_explicit_cancellation_removes_previous_card(self):
        e=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0];e['checked_at']=NOW.isoformat()
        cancelled=copy.deepcopy(e);cancelled['cancelled']=True
        self.assertEqual(merge_events([e],[],[cancelled],NOW),[])

    def test_full_store_snapshot_removes_missing_sessions(self):
        events=parse_ikea(ikea_html(ikea_fixture()),IKEA)
        for e in events:e['checked_at']=NOW.isoformat()
        merged=merge_events(events,[],[events[0]],NOW,full_sources={'ikea'})
        self.assertEqual(len(merged),1)

    def test_rss_articles_stay_articles_not_calendar_events(self):
        xml = """<rss><channel><title>510 Families</title><item>
        <title>Things to do this weekend</title><link>https://www.510families.com/weekend/</link>
        <pubDate>Wed, 04 Nov 2026 12:00:00 +0000</pubDate>
        <description>&lt;p&gt;Family ideas &amp;amp; discoveries&lt;/p&gt;</description>
        </item></channel></rss>"""
        result = parse_510_rss(xml, NOW)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['published_at'], '2026-11-04T12:00:00+00:00')
        self.assertNotIn('date', result[0])
        self.assertNotIn('start', result[0])
        self.assertEqual(result[0]['summary'], 'Family ideas & discoveries')

    def test_rss_rejects_bad_responses_and_skips_invalid_items(self):
        for xml in ['<html>Blocked</html>', '<rss>']:
            with self.assertRaises(ValueError):parse_510_rss(xml, NOW)
        def item(url, published, title='Weekend ideas'):
            return f'<item><title>{title}</title><link>{url}</link><pubDate>{published}</pubDate></item>'
        good = item('https://www.510families.com/good/', 'Wed, 04 Nov 2026 12:00:00 +0000')
        xml = '<rss><channel><title>510 Families</title>'+good+good+item('javascript:alert(1)','bad')+item('https://example.org/','Wed, 04 Nov 2026 12:00:00 +0000')+item('https://www.510families.com/old/','Tue, 01 Sep 2026 12:00:00 +0000')+item('https://www.510families.com/class/','Wed, 04 Nov 2026 12:00:00 +0000','Sponsored classes')+'</channel></rss>'
        self.assertEqual(len(parse_510_rss(xml, NOW)), 1)

    def test_bn_removed_even_when_retained_by_old_feed(self):
        event = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        event.update(source_id='bn', checked_at=NOW.isoformat())
        self.assertEqual(merge_events([event], [], [], NOW), [])
        self.assertEqual(merge_events([], [event], [], NOW), [])
        self.assertNotIn('bn', {source['id'] for source in SOURCES})
        self.assertEqual(next(source for source in SOURCES if source['id']=='510')['kind'], 'articles')

    def test_local_calendar_excludes_paid_and_out_of_area(self):
        def row(city,cost,title):
            return f'<tr><td><span class="date-display-single" content="2026-11-14T00:00:00-08:00"></span></td><td><a aria-controls="event">{title}</a><div class="collapse"><p>Fun for kids.</p><p>Time: 3PM – 4PM</p><p>Cost: {cost}</p><p>Location: Library, Main Street, {city}</p><p>Link: More</p><a href="/event">Click here for complete event details</a></div></td></tr>'
        html='<table class="views-table">'+row('Castro Valley','Free','Kids craft')+row('Castro Valley','$5','Paid kids craft')+row('Fremont','Free','Faraway kids craft')+'</table>'
        events=parse_alamedakids(html,{'id':'alamedakids','name':'Alameda Kids','url':'https://www.alamedakids.org/calendar'})
        self.assertEqual(len(events),1);self.assertEqual(events[0]['start'],'15:00')

    def referenced_library_pair(self):
        # Synthetic HTML with the same public-link structure as Alameda Kids.
        url='https://oaklandlibrary.bibliocommons.com/v2/events/6b17233c6c2ff6003a13647c'
        html=f"""<table class="views-table"><tr><td><span class="date-display-single" content="2026-12-31T00:00:00-08:00"></span></td><td><a aria-controls="event">Oakland - Noon Year's Eve</a><div class="collapse"><p>Family celebration.</p><p>Time: 11AM - 12:30PM</p><p>Cost: Free</p><p>Location: Temescal Branch, 5205 Telegraph Ave., Oakland</p><p>Link: <a href="{url}">More information</a></p><a href="/oakland-noon-years-eve-storytime-celebration">Click here for complete event details</a></div></td></tr></table>"""
        source={'id':'alamedakids','name':'Alameda Kids','url':'https://www.alamedakids.org/calendar'}
        calendar=parse_alamedakids(html,source)[0]
        calendar.update(id='saved-calendar',checked_at=NOW.isoformat())
        official=make_event(OPL,'Noon Year’s Eve Storytime Celebration','2026-12-31T11:00','2026-12-31T12:30',
                            'Oakland','Temescal Branch · Meeting Room',url+'/', 'Free family craft')
        official.update(id='organizer',checked_at=NOW.isoformat())
        return official,calendar

    def test_exact_organizer_reference_merges_and_preserves_history(self):
        official,calendar=self.referenced_library_pair()
        self.assertEqual(calendar['organizer_url'],official['url'].rstrip('/'))
        result=merge_events([official,calendar],[],[official,calendar],NOW)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['id'],'organizer')
        self.assertIn('saved-calendar',result[0]['alternate_ids'])
        self.assertEqual({x['source_id'] for x in result[0]['listings']},{'opl','alamedakids'})
        again=merge_events(result,[],[official,calendar],NOW)
        self.assertEqual(again[0]['id'],'organizer')
        self.assertIn('saved-calendar',again[0]['alternate_ids'])
        self.assertEqual(len(again),1)

    def test_reference_requires_exact_session_and_event_url(self):
        official,calendar=self.referenced_library_pair()
        later=dict(calendar,start='13:00',end='14:00')
        self.assertEqual(len(merge_events([],[],[official,later],NOW)),2)
        other_day=dict(calendar,date='2027-01-01')
        self.assertEqual(len(dedupe([official,other_day])),2)
        without=dict(calendar);without.pop('organizer_url')
        self.assertEqual(len(dedupe([official,without])),2)
        invalid=dict(calendar,organizer_url=OPL['url'])
        with self.assertRaises(ValueError):validate_event(invalid)

    def test_reference_cancellation_removes_secondary_without_ghost(self):
        official,calendar=self.referenced_library_pair()
        cancelled=dict(official,cancelled=True)
        for previous in ([official,calendar],dedupe([official,calendar])):
            self.assertEqual(merge_events(previous,[],[cancelled,calendar],NOW),[])
            self.assertEqual(merge_events(previous,[],[cancelled],NOW),[])
        later=dict(calendar,start='13:00',end='14:00')
        result=merge_events([],[],[cancelled,later],NOW)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['start'],'13:00')

    def test_missing_organizer_data_does_not_cancel_referenced_event(self):
        official,calendar=self.referenced_library_pair()
        for previous in ([official,calendar],dedupe([official,calendar])):
            result=merge_events(previous,[],[],NOW)
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]['id'],'organizer')
            self.assertIn('saved-calendar',result[0]['alternate_ids'])
        self.assertEqual(len(merge_events([],[],[calendar],NOW)),1)

    def test_library_pagination_preserves_branch_filter(self):
        url='https://oaklandlibrary.bibliocommons.com/v2/events?locations=TMA'
        self.assertEqual(library_page_url(url,1),url)
        self.assertEqual(library_page_url(url,2),url+'&page=2')
        self.assertEqual(library_page_url(OPL['url'],2),OPL['url']+'?page=2')
        data={'entities':{'eventAudiences':{'kids':{'name':'Kids'}},
            'locations':{'t':{'name':'Temescal Branch','address':{'city':'Oakland','number':'5205','street':'Telegraph'}},
                         'r':{'name':'Rockridge Branch','address':{'city':'Oakland'}}},'events':{}}}
        for branch in ['t','r']:
            data['entities']['events'][branch]={'id':branch,'definition':{'title':'Family craft','start':'2026-12-05T11:00',
                'end':'2026-12-05T12:30','audienceIds':['kids'],'branchLocationId':branch}}
        rows=parse_opl('<script data-iso-key="_0">'+json.dumps(data)+'</script>',dict(OPL,url=url))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['url'],OPL['url']+'/t/')

    def test_duplicate_sources_keep_provenance_and_saved_ids(self):
        official = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        official['checked_at'] = NOW.isoformat()
        calendar = dict(official, id='saved-calendar-card', source_id='510', source='510 Families',
                        url='https://example.org/cookie-decorating/')
        result = dedupe([calendar, official])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['source_id'], 'ikea')
        self.assertIn('saved-calendar-card', result[0]['alternate_ids'])
        self.assertEqual({item['source_id'] for item in result[0]['listings']}, {'ikea', '510'})
        # Future runs keep the secondary URL and saved ID, even if that source fails.
        refreshed = merge_events(result, [], [official], NOW)
        self.assertIn('saved-calendar-card', refreshed[0]['alternate_ids'])
        self.assertEqual(len(refreshed[0]['listings']), 2)
        self.assertEqual(dedupe(refreshed), refreshed)

    def test_refreshing_both_duplicate_sources_keeps_official_details(self):
        official = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        official['checked_at'] = NOW.isoformat()
        calendar = dict(official, id='calendar-id', source_id='510', source='510 Families',
                        url='https://example.org/same-session/')
        previous = dedupe([calendar, official])
        # Identity aliases resolve both fresh sources to the same saved ID.
        refreshed = merge_events(previous, [], [official, calendar], NOW, full_sources={'ikea'})
        self.assertEqual(len(refreshed), 1)
        self.assertEqual(refreshed[0]['source_id'], 'ikea')
        self.assertIn('calendar-id', refreshed[0]['alternate_ids'])
        self.assertEqual(len(refreshed[0]['listings']), 2)

    def test_same_title_at_different_venues_or_sessions_stays_separate(self):
        base = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        other = dict(base, id='other-place', venue='Another venue', source_id='510',
                     url='https://example.org/another-venue/')
        later = dict(base, id='later', start='16:00', end='17:00')
        self.assertEqual(len(dedupe([base, other, later])), 3)
        # Missing venues cannot establish an exact venue match.
        left = dict(base, venue='')
        right = dict(other, venue='')
        self.assertEqual(len(dedupe([left, right])), 2)

    def test_verified_alias_bridges_group_without_losing_provenance(self):
        base = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        one = dict(base, id='one', source_id='510', source='510 Families', url='https://example.org/one/', title='Calendar title')
        two = dict(base, id='two', source_id='alamedakids', source='Alameda Kids', url='https://example.org/two/', title='Other title')
        bridge = dict(base, also_listed_at=[one['url'], two['url']])
        result = dedupe([one, two, bridge])
        self.assertEqual(len(result), 1)
        self.assertEqual(set(result[0]['alternate_ids']), {'one', 'two'})
        self.assertEqual(len(result[0]['listings']), 3)

    def test_unsafe_provenance_rejected(self):
        base = parse_ikea(ikea_html(ikea_fixture()), IKEA)[0]
        base['listings'] = [dict(source_id='test', source='Test', url='javascript:alert(1)')]
        with self.assertRaises(ValueError): validate_event(base)
        base.pop('listings')
        base['alternate_ids'] = [123]
        with self.assertRaises(ValueError): validate_event(base)

    def test_query_parameters_are_preserved_and_distinct_events_stay_distinct(self):
        source={'id':'alamedakids','name':'Test source'}
        def build(title,venue,url):
            return make_event(source,title,'2026-11-14T10:00','2026-11-14T11:00','Oakland',venue,url,'For kids')
        a=build('Art A','Venue A','https://example.org/event?id=101')
        b=build('Art B','Venue B','https://example.org/event?id=102')
        self.assertEqual(a['url'],'https://example.org/event?id=101')
        self.assertNotEqual(a['id'],b['id'])
        self.assertEqual(len(dedupe([a,b])),2)
        # Even identical titles and venues can refer to distinct query IDs.
        b['title']=a['title'];b['venue']=a['venue']
        self.assertEqual(len(dedupe([a,b])),2)

    def test_same_day_single_session_reschedule_preserves_id(self):
        source={'id':'opl','name':'Library'}
        old=make_event(source,'Kids Art','2026-11-14T10:00','2026-11-14T11:00','Oakland','Temescal Branch','https://example.org/event/abc','Kids')
        old['checked_at']=NOW.isoformat()
        fresh=make_event(source,'Kids Art','2026-11-14T11:30','2026-11-14T12:30','Oakland','Temescal Branch','https://example.org/event/abc','Kids')
        merged=merge_events([old],[],[fresh],NOW)
        self.assertEqual(len(merged),1)
        self.assertEqual(merged[0]['id'],old['id'])
        self.assertEqual(merged[0]['start'],'11:30')

    def test_library_unique_date_move_preserves_saved_id_across_next_refresh(self):
        source={'id':'opl','name':'Library'}
        old=make_event(source,'Kids Art','2026-11-14T10:00','2026-11-14T11:00','Oakland','Temescal Branch','https://example.org/event/abc','Kids')
        old['checked_at']=NOW.isoformat()
        fresh=make_event(source,'Kids Art','2026-11-21T10:00','2026-11-21T11:00','Oakland','Temescal Branch','https://example.org/event/abc','Kids')
        first=merge_events([old],[],[fresh],NOW)
        second=merge_events(first,[],[fresh],NOW+timedelta(days=1))
        self.assertEqual(len(first),1)
        self.assertEqual(first[0]['id'],old['id'])
        self.assertEqual(second[0]['id'],old['id'])

    def test_query_migration_does_not_guess_when_multiple_results(self):
        source={'id':'alamedakids','name':'Calendar'}
        def make(url):
            return make_event(source,'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland','Venue',url,'Kids')
        old=make('https://example.org/event');old['checked_at']=NOW.isoformat()
        new=[make('https://example.org/event?id=1'),make('https://example.org/event?id=2')]
        merged=merge_events([old],[],new,NOW)
        self.assertEqual(len(merged),3)  # old retained cautiously; two distinct new listings
        self.assertNotEqual(new[0]['id'],new[1]['id'])

    def test_ambiguous_multiple_sessions_are_not_guessed(self):
        events=parse_ikea(ikea_html(ikea_fixture()),IKEA)
        old=events[0];old['checked_at']=NOW.isoformat()
        other=copy.deepcopy(old);other.update(id='other-slot',start='15:00',end='16:00')
        new=copy.deepcopy(old);new.update(id='moved-slot',start='13:00',end='14:00')
        merged=merge_events([old,other],[],[new,other],NOW,full_sources={'ikea'})
        self.assertNotIn(old['id'],[e['id'] for e in merged])

    def test_query_migration_preserves_unambiguous_old_id(self):
        source={'id':'alamedakids','name':'Test source'}
        old=make_event(source,'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland','Venue','https://example.org/event','Kids')
        old['checked_at']=NOW.isoformat()
        new=make_event(source,'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland','Venue','https://example.org/event?id=123','Kids')
        merged=merge_events([old],[],[new],NOW)
        self.assertEqual(len(merged),1)
        self.assertEqual(merged[0]['id'],old['id'])
        self.assertEqual(merged[0]['url'],new['url'])

    def test_tracking_parameters_do_not_duplicate_events_or_strip_meaningful_ids(self):
        source={'id':'alamedakids','name':'Calendar'}
        def build(url):return make_event(source,'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland','Craft Studio',url,'Kids')
        a=build('https://example.org/craft?id=7&utm_source=calendar&fbclid=abc')
        b=build('https://example.org/craft?id=7&utm_source=newsletter')
        c=build('https://example.org/craft?id=8&utm_source=calendar')
        self.assertEqual(len(dedupe([a,b,c])),2)
        self.assertEqual(a['id'],b['id'])
        self.assertNotEqual(a['id'],c['id'])
        self.assertIn('utm_source=calendar',a['url'])  # Organizer link remains intact.
        self.assertEqual(canonical(a['url']),'https://example.org/craft?id=7')

    def test_matching_normalization_keeps_existing_saved_id_across_tracking_change(self):
        source={'id':'alamedakids','name':'Calendar'}
        def build(url):return make_event(source,'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland','Craft Studio',url,'Kids')
        old=build('https://example.org/craft?id=7&utm_source=old')
        old['id']='existing-saved-id';old['checked_at']=NOW.isoformat()
        new=build('https://example.org/craft?id=7&utm_source=new')
        merged=merge_events([old],[],[new],NOW)
        self.assertEqual(len(merged),1)
        self.assertEqual(merged[0]['id'],'existing-saved-id')
        self.assertIn('utm_source=new',merged[0]['url'])

    def test_nonlibrary_branch_venue_allowed_but_libraries_remain_temescal_only(self):
        def event(venue,source='Calendar',source_id='alamedakids',url='https://example.org/event'):
            e=make_event({'id':source_id,'name':source},'Kids craft','2026-11-14T10:00','2026-11-14T11:00','Oakland',venue,url,'Kids')
            e['checked_at']=NOW.isoformat();return e
        cafe=event('Olive Branch Cafe · Oakland')
        rockridge=event('Rockridge Branch · Oakland')
        other=event('Other Library · Oakland')
        temescal=event('Temescal Branch · Oakland',source='Oakland Public Library',source_id='opl')
        self.assertTrue(allowed_library(cafe))
        self.assertFalse(allowed_library(rockridge))
        self.assertFalse(allowed_library(other))
        self.assertTrue(allowed_library(temescal))
        for value,expected in [(cafe,1),(rockridge,0),(other,0),(temescal,1)]:
            self.assertEqual(len(merge_events([],[],[value],NOW)),expected)

    def test_unsafe_urls_rejected(self):
        e=parse_ikea(ikea_html(ikea_fixture()),IKEA)[0];e['url']='javascript:alert(1)'
        with self.assertRaises(ValueError):validate_event(e)

    def test_ongoing_sorted_last(self):
        es=parse_ikea(ikea_html(ikea_fixture()),IKEA);e=copy.deepcopy(es[0]);e.update(id='ongoing',url='https://example.org/hunt/',date='2026-11-01',endDate='2026-12-31',ongoing=True)
        es.append(e);self.assertEqual(dedupe(es)[-1]['id'],'ongoing')

    def test_library_family_filter_and_cancellation(self):
        entities={'eventAudiences':{'kids':{'name':'Kids'},'adult':{'name':'Adults'}},'locations':{'x':{'name':'Temescal Branch','address':{'city':'Oakland','number':'1','street':'Main'}}},'events':{}}
        for id,audience,cancelled in [('good','kids',False),('cancelled','kids',True),('adult','adult',False)]:
            entities['events'][id]={'id':id,'definition':{'title':'Craft','start':'2026-11-07T10:00','end':'2026-11-07T11:00','audienceIds':[audience],'branchLocationId':'x','isCancelled':cancelled}}
        html='<script data-iso-key="_0">'+json.dumps({'entities':entities})+'</script>'
        rows=parse_opl(html,OPL)
        self.assertEqual(len(rows),2)
        self.assertEqual(len([e for e in rows if not e.get('cancelled')]),1)

if __name__=='__main__':unittest.main()
