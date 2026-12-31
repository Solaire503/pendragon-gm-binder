// Read-only dashboard selection. Keep only source keys between renders so edits
// and removals take effect even when an ordinary refresh keeps the same tale.
const Tidings = {
  _recent: [],

  collect(store) {
    const now = Number(store.year);
    const dated = year => Number.isInteger(Number(year)) && year > 0 && year <= now;
    const visible = row => row && !row.hidden && !row.private && !row.gmOnly && !row.out_of_story;
    const people = new Map([...store.living, ...store.dead]
      .filter(n => visible(n) && n.id && n.name && (!n.year_born || dated(n.year_born)) &&
        (!n.year_died || dated(n.year_died)))
      .map(n => [n.id, n]));
    const tales = [];
    const add = (category, key, title, text, links, year) => {
      if (!title || !text || (year != null && !dated(year))) return;
      tales.push({category, key, title, text, links, year});
    };
    const person = n => ({label: 'View character', npc: n.id});
    const record = (entry, year) => ({
      label: entry.type === 'battle' ? 'View battle' : 'View Chronicle', entry: entry.id, year
    });
    const mirrors = new Map();

    for (const {year, entry} of TabChronicle.records(store)) {
      if (!visible(entry)) continue;
      // Leave out tagged references to characters outside the eligible roster.
      const mentions = String(entry.text || '').matchAll(/@\[[^\]]*\]\(([^)]+)\)/g);
      if (Array.from(mentions).some(match => !people.has(match[1]))) continue;
      if (entry.type === 'battle') {
        const battle = entry.payload;
        if (!Array.isArray(battle?.participants)) continue;
        for (const fighter of battle.participants) {
          const npc = people.get(fighter.npcId);
          if (!npc || !visible(fighter)) continue;
          const stats = [];
          if (Number.isInteger(fighter.kills) && fighter.kills >= 0)
            stats.push(fighter.kills + (fighter.kills === 1 ? ' kill' : ' kills'));
          if (Number.isFinite(fighter.glory)) stats.push(fighter.glory + ' Glory');
          if (!stats.length || !(fighter.kills > 0 || fighter.glory > 0)) continue;
          add('Deeds of Arms', 'battle/' + entry.id + '/' + npc.id, npc.name,
            [battle.name || entry.text, ...stats].join(' · '), [record(entry, year), person(npc)], year);
        }
      } else if (entry.sourceEventId) {
        mirrors.set(entry.sourceEventId, {entry, year});
      } else if (!entry.auto && entry.text) {
        const category = CHRONICLE_CATS[entry.cat]?.label || 'Chronicle';
        add('Tales of the Realm', 'chron/' + entry.id, category, entry.text, [record(entry, year)], year);
      }
    }

    for (const npc of people.values()) {
      const dead = npc.status === 'Dead';
      if (!dead) {
        const details = [npc.role, npc.household, npc.notes].filter(Boolean).join(' · ');
        add('Faces of the Realm', 'face/' + npc.id, npc.name, details, [person(npc)]);
      }
      if (dated(npc.year_born))
        add('Bloodlines & Betrothals', 'birth/' + npc.id, npc.name,
          'Born in ' + npc.year_born + ' AD.', [person(npc)], npc.year_born);
      for (const event of npc.soloEvents || []) {
        if (!visible(event) || !dated(event.year) || !event.title || !event.id) continue;
        const links = [person(npc)];
        const mirror = mirrors.get(event.id);
        if (mirror && mirror.year === Number(event.year)) links.push(record(mirror.entry, mirror.year));
        add(dead ? 'Lest We Forget' : 'A Life in the Realm', 'life/' + npc.id + '/' + event.id,
          npc.name, event.title, links, event.year);
      }
    }

    for (const rel of store.relationships || []) {
      const a = people.get(rel.sourceId), b = people.get(rel.targetId);
      if (!visible(rel) || !a || !b || !rel.id || !rel.type || a === b) continue;
      const married = rel.type === 'Spouse' && rel.notes?.match(/Married (\d+) AD/);
      const links = [a, b].map(n => ({label: n.name, npc: n.id}));
      if (married) {
        add('Bloodlines & Betrothals', 'marriage/' + rel.id, a.name + ' & ' + b.name,
          'Married in ' + married[1] + ' AD.', links, Number(married[1]));
      } else if (rel.type !== 'Other') {
        // Preserve the recorded direction without inferring kinship or dates.
        add('Ties That Bind', 'tie/' + rel.id, a.name, rel.type + ' → ' + b.name, links);
      }
    }
    for (const manor of store.npcManors || []) {
      const holder = people.get(manor.holderId);
      if (!visible(manor) || !holder || holder.status === 'Dead' || !manor.id || !dated(manor.yearGranted)) continue;
      // The present holder need not be the original grantee.
      add('Lands & Legacies', 'land/' + manor.id, manor.name,
        'Grant recorded in ' + manor.yearGranted + ' AD · Current holder — ' + holder.name,
        [{label: 'View manor', manor: manor.id}, person(holder)], manor.yearGranted);
    }
    return tales;
  },

  choose(tales, another = false) {
    if (!tales.length) return null;
    const current = tales.find(t => t.key === this._recent[0]);
    if (current && !another) return current;
    const keys = new Set(tales.map(t => t.key));
    const blocked = this._recent.filter(key => keys.has(key)).slice(0, keys.size - 1);
    const pools = new Map();
    for (const tale of tales) {
      if (blocked.includes(tale.key)) continue;
      if (!pools.has(tale.category)) pools.set(tale.category, []);
      pools.get(tale.category).push(tale);
    }
    const pick = rows => rows[Math.floor(Math.random() * rows.length)];
    const tale = pick(pick([...pools.values()]));
    this._recent = [tale.key, ...blocked].slice(0, 8);
    return tale;
  },

  render(another = false) {
    const tales = this.collect(STORE);
    const tale = this.choose(tales, another);
    if (!tale) return '';
    const links = tale.links.map(link => {
      const target = link.npc ? `data-npc="${esc(link.npc)}"` : link.manor ? `data-manor="${esc(link.manor)}"` :
        `data-year="${link.year}" data-entry="${esc(link.entry)}"`;
      return `<button class="tidings-link" ${target} onclick="Tidings.open(this.dataset)">${esc(link.label)} ↗</button>`;
    }).join('');
    const text = String(tale.text).replace(/@\[([^\]]*)\]\([^)]+\)/g, '@$1');
    return `<section class="tidings" aria-label="Tidings of the Realm">
      <div class="tidings-seal" aria-hidden="true">⚜</div>
      <div class="tidings-story" aria-live="polite" aria-atomic="true">
        <div class="tidings-label">Tidings of the Realm <span>◆ ${esc(tale.category)}${tale.year ? ' · ' + esc(tale.year) + ' AD' : ''}</span></div>
        <h3>${esc(tale.title)}</h3><p>${esc(text)}</p>
        <div class="tidings-links">${links}</div>
      </div>
      ${tales.length > 1 ? '<button class="btn btn-ghost tidings-next" onclick="Tidings.next(this)">↻ Another tale</button>' : ''}
    </section>`;
  },

  next(button) {
    const card = button.closest('.tidings');
    const newCard = this.render(true);
    if (!newCard) { card.remove(); return; }
    // Retain the live region and keyboard focus while changing the story.
    const template = document.createElement('template');
    template.innerHTML = newCard;
    const story = template.content.querySelector('.tidings-story');
    card.querySelector('.tidings-story').replaceChildren(...story.childNodes);
    if (!template.content.querySelector('.tidings-next')) button.remove();
  },

  open({npc, manor, year, entry}) {
    if (npc) return Components.openNpcCard(npc);
    if (manor) {
      TabNpcManors._filter = 'all';
      APP.switchTab('npc-manors');
      return TabChronicle.focusRecord('tab-npc-manors', manor);
    }
    TabChronicle.openRecord(Number(year), entry);
  },
};
