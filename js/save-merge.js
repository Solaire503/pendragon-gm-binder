// Three-way merge of JSON snapshots. Undefined means absent (including deletion).
// Only split arrays with stable, unique IDs. Positional lists need a GM decision.
const SaveMerge = (() => {
  const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
  const same = (a, b) => {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' ||
        Array.isArray(a) !== Array.isArray(b)) return false;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length &&
      keys.every(k => Object.hasOwn(b, k) && same(a[k], b[k]));
  };
  const index = rows => Object.fromEntries(rows.map(row => [row.id, row]));
  const keyed = rows => Array.isArray(rows) && rows.every(row => object(row) && row.id) &&
    Object.keys(index(rows)).length === rows.length;

  function unpack({living, dead, exported, ...other}) {
    const rows = [...living, ...dead];
    if (!keyed(rows)) throw new Error('Missing or duplicate NPC IDs');
    return {other, npcs: index(rows), living: new Set(living.map(row => row.id))};
  }

  async function merge(original, mine, latest, decide) {
    const versions = [original, mine, latest].map(unpack);

    async function combine(path, base, local, remote) {
      if (same(local, remote) || same(remote, base)) return local;
      if (same(local, base)) return remote;
      // Both writers may have added the first entries for the same year.
      if (base === undefined && keyed(local) && keyed(remote)) base = [];
      const values = [base, local, remote];
      if (values.every(keyed)) {
        const rows = await combine(path, ...values.map(index));
        return Object.values(rows);
      }
      if (values.every(object)) {
        const keys = new Set([...Object.keys(local), ...Object.keys(remote)]);
        const result = [];
        for (const key of keys) {
          const value = await combine([...path, key], ...values.map(v => Object.hasOwn(v, key) ? v[key] : undefined));
          if (value !== undefined) result.push([key, value]);
        }
        return Object.fromEntries(result);
      }
      return decide(path.join(' → '), base, local, remote);
    }

    const result = await combine([], ...versions.map(v => v.other));
    result.living = [];
    result.dead = [];
    const ids = new Set(versions.flatMap(v => Object.keys(v.npcs)));
    for (const id of ids) {
      const rows = versions.map(v => Object.hasOwn(v.npcs, id) ?
        {collection: v.living.has(id) ? 'living' : 'dead', npc: v.npcs[id]} : undefined);
      const [base, local, remote] = rows;
      const label = ((local || remote || base).npc.name || 'NPC') + ' (' + id + ')';
      let entry;
      // Keep death and restoration decisions together with their dates and notes.
      const life = row => row && [row.collection, row.npc.status, row.npc.year_died];
      if (base && local && remote && !same(life(local), life(remote)) &&
          !same(local, base) && !same(remote, base)) {
        entry = await decide(label + ' · life status', ...rows);
      } else {
        entry = await combine([label], ...rows);
      }
      if (entry) result[entry.collection].push(entry.npc);
    }
    return result;
  }

  return {merge};
})();
