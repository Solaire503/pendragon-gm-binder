// Run with node tests/battle.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../js/tabs/battle.js'), 'utf8');

function setup() {
  const panel = {scrollTop: 25, querySelector: () => null};
  const context = {
    API: {}, APP: {_currentTab: 'battle'}, isGM: () => true,
    document: {getElementById: id => id === 'tab-battle' ? panel : {hidden: true}},
    CardPopup: {isOpen: () => false},
  };
  const tab = vm.runInNewContext(source + '\nTabBattle', context);
  tab._battle = {id: 'demo', state: 'active', currentRound: 1, turnId: 'first'};
  tab._renderedState = 'active';
  return {tab, context, panel};
}

test('GM refreshes use the last revision and leave focused notes alone', async () => {
  const {tab, context, panel} = setup();
  const calls = [];
  context.API.get = async url => {
    calls.push(url);
    return {ok: true, data: calls.length === 1
      ? {battle: {...tab._battle, roundNotes: 'new'}, revision: 'r1'}
      : {unchanged: true, revision: 'r1'}};
  };
  let renders = 0;
  tab._renderBattleConsole = () => { renders++; panel.scrollTop = 0; };
  await tab._pollTick();
  await tab._pollTick();
  context.document.activeElement = {closest: () => panel, matches: () => true};
  await tab._pollTick();
  assert.equal(renders, 1);
  assert.equal(tab._battle.roundNotes, 'new');
  assert.equal(panel.scrollTop, 25);
  assert.deepEqual(calls, ['/api/battle/state', '/api/battle/state?since=r1']);
});

test('late polls cannot overwrite a pending edit, and retry reuses the same tally ID', async () => {
  const {tab, context} = setup();
  let finish;
  context.API.get = () => new Promise(resolve => { finish = resolve; });
  const poll = tab._pollTick();
  const calls = [];
  context.API._request = async (url, method, body, headers) => {
    calls.push([body.actionId, headers['X-Battle-Turn']]);
    return calls.length === 1 ? {ok:false,status:0} : {ok:true};
  };
  const write = tab._write('POST', '/api/battle/my-kill', {actionId:'unique'});
  tab._battle.turnId = 'second';
  finish({ok:true, data:{battle:{...tab._battle, turnId:'old'},revision:'r1'}});
  await Promise.all([poll,write]);
  assert.equal(tab._battle.turnId, 'second');
  assert.deepEqual(calls, [['unique','first'],['unique','first']]);
  assert.equal(tab._pending,0);
});

test('unsaved notes block advancement and are retried before committing the round', async () => {
  const {tab,context} = setup();
  const urls = [];
  context.API._request = async url => {
    urls.push(url);
    return urls.length <= 2 ? {ok:false,status:500} : {ok:true};
  };
  const notes = '/api/battle/round-notes';
  const end = '/api/battle/round/end';
  const save = tab._write('PATCH', notes, {notes:'Important'});
  const advance = tab._write('POST', end);
  assert.equal((await save).ok,false);
  assert.equal((await advance).ok,false);
  assert.equal((await tab._write('POST',end)).ok,true);
  assert.deepEqual(urls,[notes,notes,notes,end]);
});
