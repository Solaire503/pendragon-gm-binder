"""Real session checks, isolated users, synthetic households and campaign."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ORIGIN = {'Origin': 'http://localhost'}


class PlayerViews(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        code = root / 'server.py'
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'server.py', code)
        spec = importlib.util.spec_from_file_location('views_server', code)
        self.s = s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(s)
        self.save = root / 'campaign.json'
        s.save_config({'saveFile': str(self.save)})
        def npc(name):
            return dict(id=name, name=name, household=name, skills='skill', stats='stat',
                        passions='passion', notes='public', gm_notes='SECRET',
                        statblock_template='SECRET', extra='SECRET',
                        soloEvents=[{'title':'SECRET', 'private':True}, {'title':'Deed'}])
        self.data = dict(version=6, year=510, living=[npc('Oak'), npc('Elm')],
                         dead=[npc('Ash')], extension='SECRET',
                         manors={k:dict(knight=k, notes=k+' detail',
                                 history=[dict(year=509, treasury=1, notes='old'),
                                          dict(year=510, treasury=3, notes='annual')])
                                 for k in ('Oak','Elm')},
                         chronicle={'510':[{'text':'Public'}] + [{'text':'SECRET', key:True}
                                    for key in ('private','hidden','gmOnly')]})
        self.save.write_text(json.dumps(self.data))
        self.users = [dict(username=name, role=role, household=hh, session_nonce='test')
                      for name,role,hh in [('gm','gm',None),('one','player','oak'),
                                           ('two','player','Elm'),('guest','player',None),
                                           ('viewer','observer','Oak')]]
        s.save_users(self.users)

    def client(self, name):
        client = self.s.app.test_client()
        user = next(u for u in self.users if u['username'] == name)
        with client.session_transaction() as session:
            session.update(username=name, role=user['role'], household=user['household'], nonce='test')
        return client

    def test_scope_and_manor_summaries(self):
        for name, own in [('one','Oak'), ('two','Elm'), ('viewer',None), ('guest',None)]:
            with self.subTest(name=name):
                c = self.client(name)
                r = c.get('/api/player-load')
                self.assertEqual(r.status_code, 200)
                self.assertNotIn(b'SECRET', r.data)
                self.assertEqual(r.json['chronicle']['510'], [{'text':'Public'}])
                for n in r.json['living'] + r.json['dead']:
                    self.assertEqual(n['notes'], 'public')
                    for field in ['stats','skills','passions']:
                        self.assertEqual(field in n, n['household'] == own)
                for key, manor in r.json['manors'].items():
                    if key == own:
                        self.assertEqual(manor, self.data['manors'][key])
                    else:
                        self.assertEqual(manor, dict(knight=key, history=[dict(year=510, treasury=3)]))
        self.assertEqual(self.client('gm').get('/api/load').json, self.data)

    def test_access_and_edits(self):
        c = self.client('one')
        for url in ('/api/load','/api/notes/two','/api/horses/Elm','/api/arcs','/api/prep',
                    '/api/users','/js/data/seed-npcs.js','/js/data/seed-manors.js'):
            self.assertEqual(c.get(url).status_code, 403, url)
        for name, npc in [('one','Elm'),('viewer','Oak'),('guest','Oak')]:
            r = self.client(name).patch('/api/npc/'+npc, headers=ORIGIN, json=dict(name='Bad'))
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client('guest').post('/api/succession',headers=ORIGIN,
                         json=dict(new_pk_id='Oak')).status_code,403)
        r = c.patch('/api/npc/Oak',headers=ORIGIN,json=dict(name='New',gm_notes='Bad',household='Elm'))
        self.assertEqual(r.json['npc']['name'],'New')
        self.assertNotIn(b'SECRET',r.data)
        self.data['living'][0]['name'] = 'New'
        self.assertEqual(json.loads(self.save.read_text()),self.data)

    def test_reassignment_invalidates_live_session(self):
        for key, value in [('household','Elm'), ('role','observer')]:
            client = self.client('one')
            self.users[1][key] = value
            self.s.save_users(self.users)
            self.assertEqual(client.get('/api/player-load').status_code,401)

    def test_conditional_poll(self):
        c = self.client('one')
        first = c.get('/api/player-load')
        headers = {'If-None-Match': first.headers['ETag']}
        with patch.object(self.s, '_player_campaign', side_effect=AssertionError):
            idle = c.get('/api/player-load', headers=headers)
            self.assertEqual((idle.status_code,idle.data),(304,b''))
        self.assertEqual(self.client('two').get('/api/player-load',headers=headers).status_code,200)
        self.data['year'] = 511
        self.s._atomic_write(self.save,json.dumps(self.data))
        changed = c.get('/api/player-load',headers=headers)
        self.assertEqual(changed.json['year'],511)
        self.assertNotEqual(changed.headers['ETag'],first.headers['ETag'])

    def test_private_links_survive_player_tree_save(self):
        self.data['dead'][0]['hidden'] = True
        self.data['relationships'] = [
            dict(id='hidden', sourceId='Oak', targetId='Ash', type='Child', notes='SECRET'),
            dict(id='private', sourceId='Oak', targetId='Elm', type='Child', private=True),
            dict(id='visible', sourceId='Oak', targetId='Elm', type='Sibling')]
        self.save.write_text(json.dumps(self.data))
        client = self.client('one')
        view = client.get('/api/player-load').json
        self.assertEqual(view['dead'], [])
        self.assertEqual(view['relationships'], self.data['relationships'][2:])
        result = client.post('/api/relationships', headers=ORIGIN, json={'relationships': []})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(json.loads(self.save.read_text())['relationships'], self.data['relationships'][:2])
        self.s.BOT_KEY = 'test-bot'
        bot = client.get('/api/bot/npcs', headers={'Authorization': 'Bearer test-bot'})
        self.assertEqual([n['name'] for n in bot.json['npcs']], ['Oak','Elm'])
