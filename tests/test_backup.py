"""Exercise backup and recovery with a private home and a local destination."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest

from scripts.backup_binder import build

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


class Backup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = home = Path(temp.name)
        self.root = root = home / 'pendragon'
        (root / 'player_data/test').mkdir(parents=True)
        (root / 'player_data/test/notes.json').write_text('{"general":"hello"}')
        (home / 'caliburn-bot').mkdir()
        (home / 'caliburn-bot/.env').write_text('TEST=yes')
        (root / 'secrets.env').write_text('TEST=yes')
        (root / 'users.json').write_text('[{"username":"test"}]')
        (root / 'arcs.json').write_text('[]')
        (root / 'session-prep.json').write_text('[]')
        (root / 'battle-state.json').write_text('{"active":null,"archived":{}}')
        (root / 'binder-save.json').write_text('unused')
        self.save = home / 'archives/campaign B.json'
        self.save.parent.mkdir()
        self.save.write_text('{"living":[{"id":"knight"}],"dead":[]}')
        (root / 'config.json').write_text(json.dumps({'saveFile': str(self.save)}))
        self.archive = home / 'backup.tar.gz'

    def test_restore_selected_campaign(self):
        build(self.home, self.archive)
        restored = self.home / 'restore'
        with tarfile.open(self.archive) as archive:
            archive.extractall(restored, filter='data')
        config = json.loads((restored / 'pendragon/config.json').read_text())
        selected = restored / Path(config['saveFile']).relative_to(self.home)
        self.assertEqual(selected.read_bytes(), self.save.read_bytes())
        self.assertFalse((restored / 'pendragon/binder-save.json').exists())
        self.assertEqual((restored / 'pendragon/player_data/test/notes.json').read_text(),
                         '{"general":"hello"}')

    def test_invalid_inputs(self):
        for i, (path, raw) in enumerate([
            (self.save, '{"living":[{"id":"x"}],"dead":[{"id":"x"}]}'),
            (self.root / 'comments.json', '{'),
            (self.root / 'users.json', '[]'),
        ]):
            original = path.read_bytes() if path.exists() else None
            path.write_text(raw)
            with self.assertRaises(ValueError):
                build(self.home, self.home / f'{i}.tar.gz')
            if original is None:
                path.unlink()
            else:
                path.write_bytes(original)

    @unittest.skipUnless(shutil.which('rclone'), 'requires rclone')
    def test_local_upload_and_retention(self):
        (self.root / 'scripts').mkdir()
        shutil.copyfile(SCRIPTS / 'backup_binder.py', self.root / 'scripts/backup_binder.py')
        remote = self.home / 'local'
        remote.mkdir()
        script = (SCRIPTS / 'backup-binder.sh').read_text()
        self.assertIn('remote=gdrive:pendragon-backups', script)
        script = script.replace('remote=gdrive:pendragon-backups', 'remote="$HOME/local"')
        def run(body):
            return subprocess.run(['bash', '-c', body], cwd=self.home,
                                  env={'HOME': str(self.home), 'PATH': os.environ['PATH'],
                                       'RCLONE_CONFIG': '/dev/null'}).returncode
        old = remote / 'pendragon-backup-2000-01-01.tar.gz'
        unrelated = remote / 'other.tar.gz'
        for file in (old, unrelated):
            file.write_bytes(b'old')
            os.utime(file, (0, time.time() - 40 * 86400))
        (self.root / 'arcs.json').unlink()
        self.assertNotEqual(run(script), 0)
        self.assertEqual(set(remote.iterdir()), {old, unrelated})
        (self.root / 'arcs.json').write_text('[]')
        self.assertNotEqual(run(script.replace('rclone check ', 'false ')), 0)
        self.assertTrue(old.exists())
        self.assertEqual(run(script), 0, (self.home / 'backup-binder.log').read_text())
        self.assertFalse(old.exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(len(list(remote.glob('pendragon-backup-*.tar.gz'))), 1)
