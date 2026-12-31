"""Build and verify a private, home-relative Binder backup. No network access."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tarfile

REQUIRED = ('battle-state.json', 'arcs.json', 'session-prep.json', 'users.json', 'secrets.env')
OPTIONAL = ('submissions.json', 'comments.json', 'broadcast_tasks.json')


def check_json(name, raw, campaign=False):
    if not raw.strip() and (name.lower().endswith('.json') or name.endswith('.env')):
        raise ValueError(f'Empty input: {name}')
    if not name.lower().endswith('.json'):
        return
    data = json.loads(raw)
    if campaign:
        if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ('living', 'dead')):
            raise ValueError('Missing living or dead roster')
        ids = [npc.get('id') for npc in data['living'] + data['dead']]
        if not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Missing or duplicate NPC IDs')
    elif name == 'pendragon/battle-state.json':
        if not isinstance(data, dict) or not isinstance(data.get('archived'), dict) or 'active' not in data:
            raise ValueError('Invalid battle file')
        if data['active'] is not None and not isinstance(data['active'], dict):
            raise ValueError('Invalid active battle')
    elif name == 'pendragon/config.json' or Path(name).name == 'notes.json':
        if not isinstance(data, dict):
            raise ValueError(f'Expected an object in {name}')
        if name.endswith('/notes.json'):
            impressions = data.get('impressions', {})
            if (not all(isinstance(data.get(k, ''), str) for k in ('general', 'manor_notes'))
                    or not isinstance(impressions, dict)
                    or not all(isinstance(v, str) for v in impressions.values())):
                raise ValueError(f'Invalid notes in {name}')
    elif Path(name).name in (*OPTIONAL, 'users.json', 'arcs.json', 'session-prep.json',
                             'pins.json', 'notifications.json', 'tasks.json', 'horses.json'):
        kind = str if name.endswith('/pins.json') else dict
        if not isinstance(data, list) or not all(isinstance(row, kind) for row in data):
            raise ValueError(f'Invalid list in {name}')
        if name == 'pendragon/users.json' and not data:
            raise ValueError('No users found')


def player_files(folder):
    # Do not follow links or silently skip inaccessible subdirectories.
    for path in sorted(folder.iterdir()):
        if path.is_symlink():
            raise ValueError(f'Unexpected link in player data: {path.name}')
        if path.is_dir():
            yield from player_files(path)
        else:
            yield path


def build(home, output):
    home = home.resolve()
    root = home / 'pendragon'
    config = root / 'config.json'
    settings = config.read_bytes()
    selected = Path(json.loads(settings)['saveFile'])
    campaign = (root / selected).resolve(strict=True)
    if campaign != root / selected:
        raise ValueError('Use a direct campaign path without links or parent traversal')
    if not campaign.is_relative_to(home) or campaign.suffix.lower() != '.json':
        raise ValueError('Selected campaign must be a JSON file under the backup home')
    players = root / 'player_data'
    if players.is_symlink() or not players.is_dir():
        raise ValueError('Missing or linked player data directory')
    files = [config, campaign, home / 'caliburn-bot/.env', *(root / f for f in REQUIRED)]
    for filename in OPTIONAL:
        path = root / filename
        try:
            path.lstat()
        except FileNotFoundError:
            print(f'Optional file absent: {filename}')
        else:
            files.append(path)
    files.extend(player_files(players))
    expected = {}
    with tarfile.open(output, 'x:gz') as archive:
        for path in files:
            name = path.relative_to(home).as_posix()
            if name in expected or path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError(f'Unexpected or duplicate input: {name}')
            raw = path.read_bytes()
            check_json(name, raw, path == campaign)
            expected[name] = hashlib.sha256(raw).digest()
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(raw), 0o600
            member.mtime = int(path.stat().st_mtime)
            archive.addfile(member, io.BytesIO(raw))
    if config.read_bytes() != settings:
        raise ValueError('Configuration changed during backup')
    # Read through EOF to verify the gzip trailer, then verify each member.
    with gzip.open(output, 'rb') as stream:
        while stream.read(1024 * 1024):
            pass
    with tarfile.open(output, 'r:gz') as archive:
        for member in archive:
            if not member.isfile() or hashlib.sha256(archive.extractfile(member).read()).digest() != expected.pop(member.name):
                raise ValueError(f'Backup verification failed for {member.name}')
    if expected:
        raise ValueError('Backup missing required members')
    print(f'Verified {len(files)} files including {campaign.name}')


if __name__ == '__main__':
    build(Path.home(), Path(sys.argv[1]))
