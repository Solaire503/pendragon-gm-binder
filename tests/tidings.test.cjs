// Run with node tests/tidings.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const read = file => fs.readFileSync(path.join(__dirname, '../js/' + file + '.js'), 'utf8');
const components = read('components');
const scripts = [components.slice(components.indexOf('const esc ='), components.indexOf('window.esc =')),
  read('tabs/chronicle'), read('tabs/battle'), read('tidings')].join('\n');

function setup() {
  const battle = (id, name) => ({type:'battle', id, text:name, payload:{name, size:'fight', outcome:'victory',
    participants:[{npcId:'a', kills:1, glory:20}], gmNotes:'SECRET'}});
  const STORE = {
    year:510,
    living:[
      {id:'a',name:'Dame Ash',role:'Knight',year_born:481,gm_notes:'SECRET',notes:'Falconer',
        soloEvents:[{id:'j',year:505,title:'Won a joust',userNotes:'SECRET'},
          {id:'future',year:520,title:'SECRET'}]},
      {id:'b',name:'Sir Birch',role:'Knight'},
      {id:'h',name:'SECRET',out_of_story:true,year_born:490},
      {id:'f',name:'SECRET',year_born:520}
    ],
    dead:[{id:'d',name:'Sir Oak',status:'Dead',year_died:500,soloEvents:[{id:'ride',title:'Rode east',year:498}]}],
    relationships:[{id:'r',type:'Sibling',sourceId:'a',targetId:'b'},
      {id:'w',type:'Spouse',sourceId:'a',targetId:'d',notes:'Married 499 AD'},
      {id:'x',type:'Spouse',sourceId:'a',targetId:'b',notes:'Married 522 AD'},
      {id:'q',type:'Sibling',sourceId:'h',targetId:'b'}],
    npcManors:[{id:'m',name:'Valley',holderId:'b',yearGranted:507,notes:'SECRET'}],
    chronicle:{505:[battle('one','North'),battle('two','South'),
      {id:'mirror',text:'Dame Ash — Won a joust',sourceEventId:'j'},
      {id:'event',cat:'campaign',text:'A feast was held.'},
      {id:'secret',private:true,text:'SECRET'}, {id:'mention',text:'@[SECRET](h)'}],
      508:[battle('three','West')],511:[battle('four','SECRET')]}
  };
  const context = vm.createContext({STORE,Math:Object.create(Math)});
  const tabs = vm.runInContext(scripts + '\n;({Tidings,TabChronicle,TabBattle})', context);
  return {STORE, context, ...tabs};
}

test('eight categories cite eligible sources, without duplicating life events or reading GM notes', () => {
  const {STORE,Tidings} = setup();
  const before = JSON.stringify(STORE);
  const tales = Tidings.collect(STORE);
  assert.equal(new Set(tales.map(t => t.category)).size,8);
  assert.doesNotMatch(JSON.stringify(tales), /SECRET|522|520/);
  assert.equal(tales.filter(t => t.text.includes('Won a joust')).length,1);
  assert.equal(tales.find(t => t.key === 'life/a/j').links[1].entry,'mirror');
  assert.equal(tales.find(t => t.key === 'battle/one/a').text,'North · 1 kill · 20 Glory');
  assert.equal(tales.find(t => t.key === 'life/d/ride').category,'Lest We Forget');
  assert.equal(tales.find(t => t.key === 'marriage/w').year,499);
  assert.equal(JSON.stringify(STORE),before);
});

test('category is drawn first and selection is stable until cycled or removed', () => {
  const {Tidings,context} = setup();
  const rows = Array.from({length:40},(_,i)=>({category:'common',key:String(i)}));
  rows.push({category:'rare',key:'r'});
  context.Math.random = () => .6;
  assert.equal(Tidings.choose(rows).key,'r');
  context.Math.random = () => 0;
  assert.equal(Tidings.choose(rows).key,'r');
  const sequence = Array.from({length:9},()=>Tidings.choose(rows,true).key);
  assert.equal(new Set(sequence).size,9);
  assert.equal(Tidings.choose([rows[0]]).key,'0');
  assert.equal(Tidings.choose([],true),null);
});

test('empty sources are omitted and dashboard text is escaped', () => {
  const {Tidings,STORE} = setup();
  Object.assign(STORE,{living:[],dead:[],chronicle:{}});
  assert.equal(Tidings.render(),'');
  STORE.chronicle[505] = [{id:'e"',text:'<script>alert(1)</script>'}];
  const html = Tidings.render();
  assert.match(html,/&lt;script&gt;/);
  assert.doesNotMatch(html,/<script>|Another tale/);
});

test('battle index uses entry IDs, distinguishes same-year battles and excludes future records', () => {
  const {TabBattle,TabChronicle,STORE} = setup();
  const html = TabBattle._pastBattles();
  assert.ok(html.indexOf('West') < html.indexOf('North'));
  assert.doesNotMatch(html,/SECRET/);
  const cards = TabChronicle._renderBattles(TabChronicle._getBattles(505),505);
  for (const id of ['one','two']) {
    assert.ok(html.includes('data-entry="' + id + '"'));
    assert.ok(cards.includes('data-record="' + id + '"'));
  }
  STORE.chronicle = {};
  assert.equal(TabBattle._pastBattles(),'');
});
