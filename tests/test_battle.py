"""Battle lifecycle against an isolated server, save, archive and backup directory."""
import importlib.util
import json
import logging
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ORIGIN = {'Origin': 'http://localhost'}


class BattleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'server.py', self.root / 'server.py')
        self.save = self.root / 'test.json'
        self.save.write_text(json.dumps({'living': [], 'dead': [], 'year': 510, 'chronicle': {}}))
        self.restart()
        self.s.save_config({'saveFile': str(self.save)})
        self.bid = self.post('create')['battle']['id']
        self.patch('setup', name='Test field', year=510, morale={'current': 20, 'starting': 20})
        self.pid = self.post('participant', name='Rowan', controlledBy='player')['participant']['participantId']
        self.foe = self.post('foe', type='Rider', glory=25, kv=0.5)['foe']['foeId']
        self.post('start')

    def restart(self):
        spec = importlib.util.spec_from_file_location('battle_test', self.root / 'server.py')
        self.s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.s)
        self.s.log.setLevel(logging.CRITICAL)
        self.s.get_user = lambda user: {'role': user, 'session_nonce': 'test'}
        self.s.BOT_KEY = 'bot-test'
        self.gm = self.client('gm')

    def client(self, name):
        client = self.s.app.test_client()
        with client.session_transaction() as session:
            session.update(role=name, username=name, nonce='test')
        return client

    def call(self, endpoint, method='POST', client=None, expected=200, headers=None, **data):
        r = (client or self.gm).open('/api/battle/' + endpoint, method=method,
                                     headers={**ORIGIN, **(headers or {})}, json=data)
        self.assertIn(r.status_code, (200, 201) if expected == 200 else (expected,), (endpoint, r.json))
        return r.json

    def post(self, endpoint, **kw):
        return self.call(endpoint, **kw)

    def patch(self, endpoint, **kw):
        return self.call(endpoint, 'PATCH', **kw)

    def state(self, client=None):
        return (client or self.gm).get('/api/battle/state').json['battle']

    def test_commit_retry_after_archive_failure_and_restart(self):
        self.post('round/end', round=1)
        self.post('finalize')
        args = dict(battleId=self.bid, outcome='victory', gmNarrative='Field won')
        with patch.object(self.s, '_archive_battle', side_effect=OSError('disk full')):
            self.post('commit', **args, expected=500)
        first = json.loads(self.save.read_text())['chronicle']['510']
        self.restart()
        self.post('commit', **args)
        self.assertEqual(json.loads(self.save.read_text())['chronicle']['510'], first)
        self.assertEqual(len(first), 1)
        self.assertIsNone(self.state())
        archive = json.loads(self.s.BATTLE_FILE.read_text())['archived']
        self.assertEqual(archive[self.bid]['gmNarrative'], 'Field won')
        self.post('commit', **args)
        self.assertEqual(json.loads(self.save.read_text())['chronicle']['510'], first)

    def test_round_notes_private(self):
        self.patch('round-notes', notes='private clue')
        self.post('finalize')
        player = self.client('player')
        self.assertNotIn('private clue', json.dumps(self.state(player)))
        self.post('commit', battleId=self.bid, outcome='victory', gmNarrative='Public tale')
        for r in [player.get('/api/player-load'), self.gm.get('/api/bot/chronicle',
                  headers={'Authorization':'Bearer bot-test'})]:
            self.assertEqual(r.status_code, 200)
            self.assertNotIn('private clue', r.text)
            self.assertIn('Public tale', r.text)
        self.assertIn('private clue', self.s.BATTLE_FILE.read_text())
        self.assertNotIn('private clue', self.s._build_battle_digest(
            json.loads(self.s.BATTLE_FILE.read_text())['archived'][self.bid], 'victory'))

    def test_status_change_alone_counts_as_activity(self):
        self.patch('participant/' + self.pid + '/status', status='major_wound')
        self.assertEqual(len(self.post('finalize')['battle']['rounds']), 1)

    def test_reversing_enemy_result_cancels_award(self):
        eid = self.post('participant/' + self.pid + '/enemy', foeId=self.foe)['enemy']['enemyId']
        for status in ['captured','dead','dead','fled']:
            self.post('enemy/' + eid + '/status', status=status)
            ledger = self.state()['participants'][0]['killLedger']
            self.assertEqual(len(ledger), int(status != 'fled'))
        self.post('enemy/' + eid + '/undo')
        self.assertFalse(self.state()['participants'][0]['killLedger'])

    def test_concurrent_tallies_and_restart(self):
        def record(i):
            player = self.client('player')
            self.post('my-kill', client=player, participantId=self.pid, foeId=self.foe)
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(record, range(12)))
        self.restart()
        ledger = self.state()['participants'][0]['killLedger']
        self.assertEqual(len({k['killId'] for k in ledger}), 12)
        self.assertEqual(sum(k['glory'] for k in ledger), 300)

    def test_corrupt_file_stays_intact(self):
        self.s.BATTLE_FILE.write_text('{"active":')
        self.post('create', expected=500)
        self.assertEqual(self.s.BATTLE_FILE.read_text(), '{"active":')

    def test_late_update_after_round_and_undo(self):
        turn = self.state()['turnId']
        headers = {'X-Battle-ID':self.bid, 'X-Battle-Turn':turn}
        self.post('round/end', headers=headers, round=1)
        self.post('round/end', headers=headers, round=1, expected=409)
        self.post('my-kill', headers=headers, client=self.client('player'),
                  participantId=self.pid, foeId=self.foe, expected=409)
        self.post('round/back')
        self.patch('round-notes', headers=headers, notes='stale', expected=409)
        self.assertFalse(self.state()['roundNotes'])
        self.post('morale', delta=-1, headers={'X-Battle-ID':'unrelated'}, expected=409)

    def test_complete_undo_and_player_privacy(self):
        self.patch('conroi-commander', participantId=self.pid)
        self.patch('round-notes', notes='secret')
        self.post('participant/' + self.pid + '/enemy', foeId=self.foe, hp=16)
        self.post('my-kill', participantId=self.pid, foeId=self.foe)
        self.post('my-morale', client=self.client('player'), delta=-3)
        first = self.state()
        self.post('round/end', round=1)
        self.patch('conroi-commander', participantId=None)
        self.call('foe/' + self.foe, method='DELETE')
        self.post('morale', delta=-9)
        self.post('participant', name='Reinforcement')
        self.restart()
        player = self.state(self.client('player'))
        self.assertNotIn('snapshot', player['rounds'][0])
        self.assertNotIn('secret', json.dumps(player))
        self.assertNotIn('killLedger', self.state(self.client('other'))['participants'][0])
        self.assertNotIn('enemies', self.state()['rounds'][0]['snapshot']['participants'][0])
        restored = self.post('round/back')['battle']
        for key in ['participants','morale','roundNotes','conroiCommanderId','foes','currentRound','rounds']:
            self.assertEqual(restored[key], first[key],key)
        self.assertNotIn('hp', self.state(self.client('player'))['participants'][0]['enemies'][0])

    def test_same_action_retry_and_permissions(self):
        data = dict(participantId=self.pid, foeId=self.foe, actionId='client-tally')
        self.post('my-kill', client=self.client('other'), **data, expected=403)
        self.post('my-morale', client=self.client('player'), delta=1, expected=403)
        first = self.post('my-kill', client=self.client('player'), **data)
        self.restart()
        self.assertEqual(self.post('my-kill', client=self.client('player'), **data), first)
        self.post('my-kill', client=self.client('player'), **dict(data,actionId='new'))
        self.assertEqual(len(self.state()['participants'][0]['killLedger']), 2)

    def test_unchanged_poll_skips_disk_parse_and_restore_invalidates_cache(self):
        url = '/api/battle/state'
        revision = self.gm.get(url).json['revision']
        with patch.object(Path, 'read_text', side_effect=AssertionError('unexpected read')):
            self.assertTrue(self.gm.get(url+'?since='+revision).json['unchanged'])
            self.assertTrue(self.gm.get('/api/battle/active').json['active'])
        old = self.s.BATTLE_FILE.read_text()
        self.post('morale',delta=-1)
        self.assertEqual(self.gm.get(url+'?since='+revision).json['battle']['morale']['current'],19)
        self.s.BATTLE_FILE.write_text(old)
        self.assertEqual(self.state()['morale']['current'],20)

    def test_failed_write_does_not_publish_mutation(self):
        with patch.object(self.s, '_atomic_write', side_effect=OSError):
            self.post('morale', delta=-2, expected=500)
        self.assertEqual(self.state()['morale']['current'],20)

    def test_recovery_before_chronicle_preserves_outcome_and_blocks_abandon(self):
        self.post('finalize')
        original = self.s._atomic_write
        def fail_save(path, text):
            if path == self.save:
                raise OSError('full')
            original(path, text)
        with patch.object(self.s,'_atomic_write', side_effect=fail_save):
            self.post('commit', battleId=self.bid, outcome='defeat', gmNarrative='First tale',expected=500)
        self.restart()
        self.assertNotIn('pendingCommit', self.state(self.client('player')))
        self.assertEqual(self.state()['pendingCommit']['outcome'], 'defeat')
        self.post('resume',expected=409)
        self.call('abandon',method='DELETE',expected=409)
        self.post('commit',battleId=self.bid)
        entry, = json.loads(self.save.read_text())['chronicle']['510']
        self.assertEqual(entry['payload']['gmNarrative'],'First tale')
        self.assertEqual(entry['payload']['outcome'],'defeat')

    def test_manual_scores_are_gm_only_and_reach_chronicle_once(self):
        player = self.client('player')
        tally = self.post('my-kill',client=player,participantId=self.pid,custom='Red shield')['kill']
        url = f"participant/{self.pid}/tally/{tally['killId']}"
        self.patch(url,client=player,glory=25,kv=0.5,expected=403)
        self.patch(url,glory=-1,kv=0.5,expected=422)
        for _ in range(2):
            self.patch(url,glory=35,kv=0.75)
        self.post('finalize')
        other = self.state(self.client('other'))['participants'][0]
        self.assertNotIn('killLedger',other)
        self.assertEqual(other['killCount'],1)
        self.post('commit',battleId=self.bid,outcome='victory')
        row = json.loads(self.save.read_text())['chronicle']['510'][0]['payload']['participants'][0]
        self.assertEqual((row['kills'],row['glory'],row['kv']), (1,35,0.75))

    def test_reassignment_and_undo_keep_one_ledger(self):
        second = self.post('participant', name='Ash')['participant']['participantId']
        eid = self.post('participant/' + self.pid + '/enemy',foeId=self.foe)['enemy']['enemyId']
        self.post(f'enemy/{eid}/status',status='dead')
        self.post(f'enemy/{eid}/reassign',targetPid=second)
        rows = self.state()['participants']
        self.assertFalse(rows[0]['killLedger'])
        self.assertEqual(rows[1]['killLedger'][0]['glory'],25)
        self.post(f'enemy/{eid}/undo')
        self.assertFalse(any(p['killLedger'] for p in self.state()['participants']))

    def test_finalize_after_round_end_does_not_add_empty_round(self):
        self.post('round/end', round=1)
        self.post('finalize')
        self.post('resume')
        self.post('finalize')
        self.assertEqual(len(self.state()['rounds']),1)
        self.post('commit',battleId=self.bid,outcome='indecisive')
        self.assertNotEqual(self.post('create')['battle']['id'],self.bid)
        self.assertIn(self.bid,json.loads(self.s.BATTLE_FILE.read_text())['archived'])
