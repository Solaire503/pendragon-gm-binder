// Run with node --test tests/save-sync.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const crypto = require('node:crypto');
const code = ['save-merge', 'store'].map(name =>
  fs.readFileSync(path.join(__dirname, '../js/' + name + '.js'), 'utf8')).join('\n');
const base = {version: 6, year: 510, living: [{id: 'a', name: 'Bran', status: 'Alive'}],
  dead: [], relationships: [], chronicle: {}, extension: {active: true}};
const snapshot = (npc, other) => ({...base, living: [{...base.living[0], ...npc}], ...other});
const response = (body, revision, status = 200) => new Response(JSON.stringify(body),
  {status, headers: {'X-Binder-Revision': revision}});
function setup() {
  const store = new Map();
  const context = vm.createContext({crypto, console, window: {__USER__: {role: 'gm', username: 'gm'}},
    localStorage: {setItem() {}}, setTimeout() {}, clearTimeout() {}, confirm: () => true,
    sessionStorage: {setItem: (k,v) => store.set(k,v), getItem: k => store.get(k), removeItem: k => store.delete(k)},
    FileSync: {setStatus() {}}, Toast: {error() {}}});
  const {S, merge} = vm.runInContext(code + '\n;({S:STORE, merge:SaveMerge.merge})', context);
  S._revision = 'file.1';
  S._baseText = JSON.stringify(base);
  S.importJSON(S._baseText);
  return {S, context, merge};
}

test('merges new NPCs, independent fields, relationships and chronicle edits', async () => {
  const {S, merge} = setup();
  const localId = S.addNpc({name:'Local'});
  S.updateNpc('a', {role:'Page'});
  const latest = snapshot({name:'Remote'}, {relationships:[{id:'r'}], chronicle:{510:[{id:'e'}]}});
  latest.living.push({id:'npc-002', name:'New'});
  const result = await merge(base, JSON.parse(S.exportJSON()), latest);
  assert.equal(result.living.length, 3);
  assert.equal(result.living[0].role, 'Page');
  assert.equal(result.living[0].name, 'Remote');
  assert.ok(result.living.find(n => n.id === localId));
  assert.equal(result.relationships[0].id, 'r');
  assert.equal(result.chronicle[510][0].id, 'e');
  assert.equal(result.extension.active, true);
});

test('deletions, death and edit conflicts use IDs across both lists', async () => {
  const {merge} = setup();
  const gone = {...base, living: []};
  const dead = {...gone, dead: [{...base.living[0], status:'Dead', year_died:510}]};
  assert.equal((await merge(base, gone, base)).living.length, 0);
  const moved = await merge(base, base, dead);
  assert.equal(moved.dead.length, 1);
  assert.equal(moved.living.length, 0);
  for (const other of [gone, dead]) {
    let prompts = 0;
    const result = await merge(base, snapshot({name:'Local'}), other, (label, original, mine, remote) => {
      prompts++;
      assert.match(label, /Local/);
      assert.equal(original.npc.name, 'Bran');
      return remote;
    });
    assert.equal(prompts, 1);
    assert.equal(result.living.length, 0);
    assert.equal(result.dead.length, other.dead.length);
  }
});

test('rechecks the revision after review and prompts again if the same field changed', async () => {
  const {S, context} = setup();
  S.updateNpc('a',{name:'Mine'});
  let count = 0;
  const choices = [];
  context.FileSync.chooseConflict = (label, original, local, remote) => {
    choices.push([original, local, remote]);
    return local;
  };
  context.fetch = async (url, options) => {
    assert.equal(options.headers['X-Binder-Revision'], 'file.' + (++count));
    if (count < 3) return response(snapshot({name:'Other' + count}), 'file.' + (count+1), 409);
    assert.equal(JSON.parse(options.body).living[0].name, 'Mine');
    return response({ok:true,revision:'file.4'});
  };
  assert.equal(await S.syncToFile(), true);
  assert.deepEqual(choices, [['Bran','Mine','Other1'],['Other1','Mine','Other2']]);
  assert.equal(S._dirty, false);
});

test('a local edit during a save gets its own acknowledgement', async () => {
  const {S, context} = setup();
  S.updateNpc('a',{name:'First'});
  const sent = [];
  context.fetch = async (url, opts) => {
    sent.push(JSON.parse(opts.body).living[0].name);
    if (sent.length === 1) S.updateNpc('a',{name:'Second'});
    assert.equal(S._dirty, true);
    return response({ok:true,revision:'file.' + (sent.length+1)});
  };
  await Promise.all([S.syncToFile(), S.syncToFile()]);
  assert.deepEqual(sent, ['First','Second']);
  assert.equal(S._dirty, false);
});

test('deferred choices, file switches and errors retain edits through recovery', async () => {
  const {S, context} = setup();
  S.updateNpc('a',{name:'Local'});
  context.FileSync.chooseConflict = () => { throw new DOMException('Deferred','AbortError'); };
  for (const reply of [response(snapshot({name:'Server'}),'file.2',409),
      response(base,'different.1',409), response({},'',500)]) {
    context.fetch = async () => reply;
    assert.equal(await S.syncToFile(), false);
    assert.equal(S._dirty, true);
    assert.equal(await S.loadFromFile(), 'pending');
    assert.equal(S.living[0].name, 'Local');
    assert.equal(S._revision, 'file.1');
  }
  S.rememberDraft();
  S.importJSON(JSON.stringify(base));
  assert.equal(S.restoreDraft(), true);
  assert.equal(S.living[0].name, 'Local');
});

test('even a completed local save invalidates a slow background load', async () => {
  const {S, context} = setup();
  context.fetch = async url => {
    if (url === '/api/config') return response({exists:true,configured:true});
    if (url === '/api/save') return response({ok:true,revision:'file.2'});
    S.updateNpc('a',{name:'Local'});
    await S.syncToFile();
    return response(base,'file.1');
  };
  assert.equal(await S.loadFromFile(), 'pending');
  assert.equal(S.living[0].name, 'Local');
  assert.equal(S._revision, 'file.2');
});

test('stale GM sync imports an independent server NPC and retries without prompting', async () => {
  const {S, context} = setup();
  S.updateNpc('a', {role:'Knight'});
  const latest = snapshot({skills:'Ride'}, {chronicle:{510:[{id:'remote'}]}});
  latest.living.push({id:'b', name:'Newcomer'});
  S.chronicle[510] = [{id:'local'}];
  let disk;
  context.fetch = async (url, opts) => {
    if (opts.headers['X-Binder-Revision'] === 'file.1') return response(latest, 'file.2', 409);
    assert.equal(opts.headers['X-Binder-Revision'], 'file.2');
    disk = JSON.parse(opts.body);
    return response({ok:true, revision:'file.3'});
  };
  assert.equal(await S.syncToFile(), true);
  assert.equal(disk.living[0].skills, 'Ride');
  assert.equal(disk.living[0].role, 'Knight');
  assert.equal(disk.living[1].name, 'Newcomer');
  assert.deepEqual(disk.chronicle[510].map(e => e.id), ['local','remote']);
  assert.equal(S.getNpc('b').name, 'Newcomer');
  assert.equal(S._revision, 'file.3');
});

test('a missing revision keeps the draft and sends no write', async () => {
  const {S, context} = setup();
  let requests = 0;
  S._revision = null;
  context.fetch = async () => { requests++; };
  S.updateNpc('a', {name:'Unsaved'});
  assert.equal(await S.syncToFile(), false);
  assert.equal(requests, 0);
  assert.equal(S._dirty, true);
  assert.equal(S.living[0].name, 'Unsaved');
});

test('player refresh waits for active forms and cannot undo a completed PATCH', async () => {
  const {S, context} = setup();
  context.window.__USER__.role = 'player';
  context.fetch = async () => response(snapshot({name:'Remote'}), '');
  assert.equal(await S.loadFromFile(() => false), 'pending');
  assert.equal(S.getNpc('a').name, 'Bran');
  context.fetch = async () => {
    S.applyPlayerNpc('a', {role:'Page'});
    return response(snapshot({role:'Child'}), '');
  };
  assert.equal(await S.loadFromFile(), 'pending');
  assert.equal(S.getNpc('a').role, 'Page');
  assert.equal(S._dirty, false);
});

test('dashboard, roster and cards share page placement ages', () => {
  const {S} = setup();
  for (const role of ['Child','Baby','Infant','']) {
    const ready = (age, extra) => S.needsPagePlacement({role, year_born:S.year-age, ...extra});
    assert.equal(ready(6), false);
    assert.equal(ready(7), true);
    assert.equal(ready(13), true);
    assert.equal(ready(14), false);
    assert.equal(ready(8, {page_placed:true}), false);
    assert.equal(ready(8, {status:'Dead'}), false);
  }
});
