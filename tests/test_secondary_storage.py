"""Use a private Flask instance with invented files only."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest


class SecondaryStorage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        code = Path(temp.name) / 'server.py'
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'server.py', code)
        spec = importlib.util.spec_from_file_location('storage_test_server', code)
        self.server = s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(s)
        s._session_valid = lambda: True
        s.get_user = lambda name: {'role': 'gm'}
        self.client = s.app.test_client()
        with self.client.session_transaction() as session:
            session.update(username='gm', role='gm')
        self.folder = s.PLAYER_DATA_DIR / 'gm'
        self.folder.mkdir(parents=True, exist_ok=True)

    def test_replacement_endpoints(self):
        for key, payload, damaged in [
            ('notes', {'general': 'test'}, b'{"impressions":{"a":false}}'),
            ('horses', {'horses': []}, b'[42]'),
            ('pins', {'pins': ['npc-001']}, b'[{}]'),
        ]:
            url = '/api/' + key
            path = self.folder / (key + '.json')
            def save():
                return self.client.post(url, json=payload, headers={'Origin': 'http://localhost'})
            self.assertEqual(save().status_code, 200)
            for raw in (damaged, b'{', b'null', b'\xff'):
                with self.subTest(key=key, raw=raw):
                    path.write_bytes(raw)
                    self.assertEqual(self.client.get(url).status_code, 500)
                    response = save()
                    self.assertEqual(response.status_code, 500)
                    self.assertIn(path.name, response.json['error'])
                    self.assertEqual(path.read_bytes(), raw)

    def test_shared_files(self):
        s = self.server
        for path in (s.ARCS_FILE, s.SESSION_PREP_FILE, s.USERS_FILE, s.SUBMISSIONS_FILE,
                     s.COMMENTS_FILE, s.BROADCAST_TASKS_FILE, s.CONFIG_FILE, self.folder / 'tasks.json'):
            with self.subTest(path=path.name):
                default = {} if path == s.CONFIG_FILE else []
                path.write_bytes(b'[null]')
                with self.assertRaises(s.StoredDataError):
                    s._read_json(path, default)
                with self.assertRaises(s.StoredDataError):
                    s._write_json(path, default)
                self.assertEqual(path.read_bytes(), b'[null]')

    def test_notification_failure_is_secondary(self):
        path = self.folder / 'notifications.json'
        path.write_bytes(b'[')
        self.server._push_notification('gm', 'test', 'test')
        self.assertEqual(path.read_bytes(), b'[')
