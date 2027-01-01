// From repo root with playwright-core and @sparticuz/chromium available.
const {chromium} = require('playwright-core');
const {spawn} = require('node:child_process');
const {createInterface} = require('node:readline');
const assert = require('node:assert/strict');

async function run() {
  const {default: bin} = await import(require.resolve('@sparticuz/chromium'));
  const browser = await chromium.launch({executablePath: await bin.executablePath(),
    args: ['--disable-gpu', '--no-zygote']});
  const worker = spawn('.venv/bin/python', ['tests/browser_fixture.py'], {stdio:['pipe','pipe','inherit']});
  const queue = [], errors = [], polls = [];
  createInterface({input:worker.stdout}).on('line', line => queue.shift()(JSON.parse(line)));
  const request = (...args) => new Promise(resolve => {
    queue.push(resolve);
    worker.stdin.write(JSON.stringify(args) + '\n');
  });
  async function tab(role) {
    const page = await browser.newPage({serviceWorkers:'block'});
    page.setDefaultTimeout(5000);
    page.on('pageerror', e => { errors.push(e.message); console.error(e.stack); });
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== 'http://localhost') return route.abort();
      const headers = Object.fromEntries(Object.entries(req.headers()).filter(
        ([k]) => ['x-binder-revision','if-none-match'].includes(k)));
      const result = await request(role, url.pathname + url.search, req.method(), req.postData(), headers);
      if (url.pathname === '/api/player-load') polls.push(result.status);
      if (url.pathname === '/api/relationships') errors.push('Unrelated tree write');
      await route.fulfill(result);
    });
    await page.goto('http://localhost/');
    await page.waitForFunction(() => window.__USER__ && STORE.year === 510);
    return page;
  }
  try {
    const player = await tab('player');
    assert.equal(await player.evaluate(() => STORE.loadFromFile()), 'unchanged');
    assert.deepEqual(polls, [200,304]);
    assert.equal(await player.evaluate(() => TabRoster._ageFlag(STORE.getNpc('npc-001'))), 'page');
    await player.evaluate(() => Components.openNpcCard('npc-001'));
    await player.getByRole('button',{name:'⚙ Place',exact:true}).click();
    await player.locator('#placement-where').fill('Test Court');
    await player.getByText('Confirm Placement',{exact:true}).click();
    await player.waitForFunction(() => STORE.getNpc('npc-001').page_placed);
    assert.equal(await player.evaluate(() => STORE._dirty), false);
    await player.reload();
    await player.waitForFunction(() => STORE.getNpc('npc-001')?.page_court === 'Test Court');
    assert.equal(await player.evaluate(() => STORE.getNpc('npc-001').role), 'Page');
    assert.equal(await player.evaluate(() => Components._applyHouseholdEdit('npc-002',{role:'Page'})), false);
    assert.equal(await player.evaluate(() => STORE.getNpc('npc-002').role), 'Child');
    console.log('Player refresh, placement, reload and refused edit passed');

    const gm = await tab('gm');
    async function compete(local, remote) {
      const result = await request('gm','/api/npc/npc-001','PATCH',JSON.stringify({name:remote}),{});
      assert.equal(result.status,200);
      await gm.evaluate(name => {
        STORE.updateNpc('npc-001',{name});
        window.outcome = STORE.syncToFile();
      },local);
      await gm.locator('dialog.save-conflict').waitFor();
    }
    const choose = async label => {
      await gm.getByRole('button',{name:label, exact:true}).click();
      return gm.evaluate(() => window.outcome);
    };
    await compete('Local', 'Remote');
    assert.deepEqual(await gm.locator('.save-choices pre').allTextContents(), ['"Bran"','"Local"','"Remote"']);
    assert.equal(await choose('Decide later'), false);
    assert.equal(await gm.evaluate(() => STORE._dirty),true);
    await gm.locator('#retrySave').click();
    await gm.getByRole('button',{name:'Use my edit'}).click();
    await gm.waitForFunction(() => !STORE._dirty);
    const disk = async () => JSON.parse((await request('gm','/api/load','GET',null,{})).body).living[0];
    assert.equal((await disk()).name,'Local');
    await compete('Another', 'Latest');
    assert.equal(await choose('Use server edit'),true);
    assert.equal((await disk()).name,'Latest');
    assert.equal((await disk()).page_court,'Test Court');
    assert.equal(await player.evaluate(() => STORE.loadFromFile()), 'loaded');
    assert.equal(await player.evaluate(() => STORE.getNpc('npc-001').name), 'Latest');
    // Simulate a profile previously used by the GM and a failed player boot.
    await player.evaluate(() => {
      localStorage.setItem('pb_version', '6');
      localStorage.setItem('pb_living', JSON.stringify([{id:'cached',name:'GM secret'}]));
    });
    await player.route('**/api/player-load', route => route.fulfill({status:503,body:'{}'}));
    await player.reload();
    await player.getByText(/Unable to load your Binder view/).waitFor();
    assert.equal(await player.evaluate(() => STORE.getNpc('cached')), null);
    assert.deepEqual(errors,[]);
    console.log('GM comparison, deferral, retry and both choices passed');
  } finally {
    await browser.close();
    worker.stdin.end();
  }
}
run().catch(e => {console.error(e);process.exitCode=1;});
