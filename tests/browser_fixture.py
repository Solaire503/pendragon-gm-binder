"""JSON-lines transport for the Chromium tests. No listening socket or real users."""
import json
from pathlib import Path
import shutil
import sys

from test_player_views import PlayerViews

ROOT = Path(__file__).resolve().parents[1]

test = PlayerViews()
try:
    test.setUp()
    s = test.s
    for name in ['index.html', 'css', 'js']:
        dest = s.BASE_DIR / name
        if name == 'index.html':
            shutil.copyfile(ROOT / name, dest)
        else:
            shutil.copytree(ROOT / name, dest, ignore=shutil.ignore_patterns('seed-*.js'))
    test.save.write_text(json.dumps(dict(version=6, year=510, living=[
        dict(id='npc-001', name='Bran', household='Oak', role='Child', year_born=502, status='Alive'),
        dict(id='npc-002', name='Rowan', household='Other', role='Child', year_born=502, status='Alive')
    ], dead=[], relationships=[], households=[dict(name='Oak', colour='#000000')],
        chronicle={}, manors={'Oak': dict(knight='Sir Test', history=[])})))
    clients = {'gm': test.client('gm'), 'player': test.client('one')}
    for line in sys.stdin:
        who, url, method, body, headers = json.loads(line)
        response = clients[who].open(url, method=method, data=body, headers={
            'Origin': 'http://localhost', 'Content-Type': 'application/json', **headers})
        print(json.dumps(dict(status=response.status_code, body=response.get_data(as_text=True),
              headers={k: v for k, v in response.headers if k.lower() in
                       ('etag', 'x-binder-revision', 'content-type', 'cache-control')})), flush=True)
finally:
    test.doCleanups()
