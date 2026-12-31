"""Exercise the Flask write lock and the browser's merge code on temporary files."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REV = 'X-Binder-Revision'


class SaveIntegrity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        code = root / 'server.py'
        shutil.copyfile(ROOT / 'server.py', code)
        spec = importlib.util.spec_from_file_location('save_test_server', code)
        self.server = s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(s)
        s.MCP_KEY = 'test-key'
        s._session_valid = lambda: True
        s.get_user = lambda name: {'role': 'gm'}
        self.save = root / 'campaign.json'
        self.save.write_text(json.dumps({
            'version': 6, 'year': 510, 'living': [{'id': 'npc-001', 'name': 'Bran', 'household': 'Test'}],
            'dead': [], 'relationships': [], 'chronicle': {},
        }))
        s.save_config({'saveFile': str(self.save)})
        self.client = self.gm()
        self.base = self.client.get('/api/load')
        self.headers = {'Origin': 'http://localhost', REV: self.base.headers[REV]}

    def gm(self):
        client = self.server.app.test_client()
        with client.session_transaction() as session:
            session.update(username='gm', role='gm')
        return client

    def create(self):
        return self.client.post('/api/mcp/npc', json={'name': 'Newcomer'},
                                headers={'Authorization': 'Bearer test-key'})

    def test_stale_gm_and_new_mcp_npc_both_survive(self):
        mine = self.base.json
        mine['living'][0]['name'] = 'Edited'
        self.assertEqual(self.create().status_code, 201)
        stale = self.client.post('/api/save', json=mine, headers=self.headers)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(json.loads(self.save.read_text()), stale.json)
        # Use the actual JS three-way merge, with no resolver for independent edits.
        script = (ROOT / 'js/save-merge.js').read_text() + """
        SaveMerge.merge(...JSON.parse(require('fs').readFileSync(0,'utf8')))
          .then(data => console.log(JSON.stringify(data)));
        """
        merged = json.loads(subprocess.check_output(
            ['node', '-e', script], text=True, input=json.dumps([self.base.json, mine, stale.json])))
        headers = {**self.headers, REV: stale.headers[REV]}
        saved = self.client.post('/api/save', json=merged, headers=headers)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json['revision'], self.client.get('/api/load').headers[REV])
        self.assertEqual([n['name'] for n in json.loads(self.save.read_text())['living']],
                         ['Edited', 'Newcomer'])

    def test_player_placement_survives_stale_gm_save_and_refresh(self):
        player = self.server.app.test_client()
        with player.session_transaction() as session:
            session.update(username='tester', role='player', household='Test')
        result = player.patch('/api/npc/npc-001', headers={'Origin': 'http://localhost'},
                              json={'role': 'Page', 'page_placed': True, 'page_court': 'Test Court'})
        self.assertEqual(result.status_code, 200)
        stale = self.client.post('/api/save', headers=self.headers, json=self.base.json)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json['living'][0]['role'], 'Page')
        refreshed = player.get('/api/player-load').json['living'][0]
        self.assertTrue(refreshed['page_placed'])
        self.assertEqual(refreshed['page_court'], 'Test Court')

    def test_disk_failure_does_not_acknowledge_save(self):
        old = self.save.read_bytes()
        with patch.object(self.server, '_atomic_write', side_effect=OSError):
            result = self.client.post('/api/save', headers=self.headers,
                                      json={**self.base.json, 'year': 511})
        self.assertEqual(result.status_code, 500)
        self.assertEqual(self.save.read_bytes(), old)

    def test_one_winner_per_revision(self):
        barrier = threading.Barrier(2)

        def save(year):
            client = self.gm()
            barrier.wait(timeout=5)
            return client.post('/api/save', json={**self.base.json, 'year': year},
                               headers=self.headers).status_code

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(workers.map(save, [511, 512]), [200, 409])

    def test_missing_revision_and_invalid_snapshot(self):
        old = self.save.read_bytes()
        self.assertEqual(self.client.post('/api/save', headers={'Origin': 'http://localhost'},
                                          json=self.base.json).status_code, 428)
        for data in [{}, {**self.base.json, 'dead': self.base.json['living']}]:
            self.assertEqual(self.client.post('/api/save', headers=self.headers, json=data).status_code, 400)
        self.assertEqual(self.save.read_bytes(), old)

    def test_corrupt_campaign_never_replaced(self):
        self.save.write_text('{"living": [')
        self.assertEqual(self.client.post('/api/save', headers=self.headers,
                                          json=self.base.json).status_code, 500)
        self.assertEqual(self.create().status_code, 500)
        self.assertEqual(self.save.read_text(), '{"living": [')

    def test_new_file_and_campaign_switch(self):
        target = self.save.with_name('second.json')
        with patch.object(Path, 'home', return_value=self.save.parent):
            def create():
                return self.client.post('/api/new', headers=self.headers,
                                        json={'saveFile': str(target), 'snapshot': self.base.json})
            with patch.object(self.server, '_atomic_write', side_effect=OSError):
                self.assertEqual(create().status_code, 500)
                self.assertEqual(self.server.get_save_path(), self.save)
            self.assertEqual(create().status_code, 200)
            self.assertEqual(create().status_code, 409)
        self.assertEqual(self.client.post('/api/save', headers=self.headers,
                                          json=self.base.json).status_code, 409)
        self.assertEqual(json.loads(target.read_text()), self.base.json)
