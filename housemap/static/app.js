// House Map: the map, the filters, the list of homes in view, the search box and Claude's picks.
(() => {
  const $ = id => document.getElementById(id);
  const css = getComputedStyle(document.documentElement);
  const colour = name => css.getPropertyValue(name).trim();
  const ABOVE = colour('--above'), BELOW = colour('--below'), MID = colour('--mid'), SURFACE = colour('--surface-1');
  const TYPES = {F: tr('Flat'), T: tr('Terraced'), S: tr('Semi-detached'), D: tr('Detached')};   // tr: i18n.js
  const KINDS = {postcode: tr('postcode'), district: tr('postcode district'), council: tr('council'), town: tr('town'), locality: tr('area')};
  const remember = (k, v) => { try { localStorage.setItem('housemap.' + k, JSON.stringify(v)); } catch (e) {} };
  const recall = k => { try { return JSON.parse(localStorage.getItem('housemap.' + k)); } catch (e) { return null; } };

  // ---------------------------------------------------------------- formatting
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const mix = (a, b, t) => 'rgb(' + rgb(a).map((x, i) => Math.round(x + (rgb(b)[i] - x) * t)).join(',') + ')';
  const gapColour = g => g == null ? null : g < 0 ? mix(MID, BELOW, Math.min(1, -g / 30)) : mix(MID, ABOVE, Math.min(1, g / 30));
  const gbp = v => v == null ? '' : '£' + Math.round(v).toLocaleString('en-GB');
  const short = v => v == null ? '' : v >= 1e6 ? '£' + (v / 1e6).toFixed(v >= 1e7 ? 1 : 2) + 'm' : '£' + Math.round(v / 1e3) + 'k';
  const pct = (v, d = 1) => v == null ? '' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(d) + '%';
  const dmy = s => s ? s.slice(8, 10) + '/' + s.slice(5, 7) + '/' + s.slice(0, 4) : '';
  const title = s => s ? s.toLowerCase().replace(/(^|[\s,(\-'/])([a-z])/g, (m, a, b) => a + b.toUpperCase()) : '';
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  function address(h) {
    const paon = title(h.paon), street = title(h.street);
    const line = paon && street ? (/\d+[a-z]?$/i.test(paon) ? paon + ' ' + street : paon + ', ' + street) : paon || street;
    const parts = [title(h.saon), line].filter(Boolean);
    return parts.length ? parts.join(', ') : h.postcode;   // never-sold homes: postcode only (EPC addresses are restricted)
  }
  const beds = b => b === 'studio' ? tr('Studio') : b ? tr('{n} bed', {n: b}) : '';
  const facts = h => [TYPES[h.ptype], beds(h.beds), h.area_m2 ? Math.round(h.area_m2) + ' m²' : '',
                      h.build_year ? tr('built {y}', {y: Math.round(h.build_year)}) : '', h.energy ? tr('EPC {e}', {e: h.energy}) : ''].filter(Boolean).join(' · ');
  const gapTag = (h, full) => h.gap_pct == null ? `<span class="gap" style="--dot:transparent">${tr('not sold')}</span>`
    : h.odd_sale ? `<span class="gap" style="--dot:transparent">${full ? pct(h.gap_pct) + ' · ' : ''}${tr('odd sale')}</span>`
    : `<span class="gap" style="--dot:${gapColour(h.gap_pct)}">${pct(h.gap_pct)}</span>`;

  // ---------------------------------------------------------------- map
  const start = recall('view') || {lat: 51.51, lon: -0.12, zoom: 11};
  const map = L.map('map', {preferCanvas: true}).setView([start.lat, start.lon], start.zoom);
  L.tileLayer(TILES, {maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
  const renderer = L.canvas({padding: 0.3});
  const layer = L.layerGroup().addTo(map), picksLayer = L.layerGroup().addTo(map);
  // The map's box changes size when the Claude pane is resized or hidden: redraw the tiles and the homes in view.
  new ResizeObserver(() => { map.invalidateSize(); later(refresh, 300); }).observe($('mapwrap'));

  // ---------------------------------------------------------------- filters
  const chosen = {types: new Set(recall('types') || []), beds: new Set(recall('beds') || [])};
  let place = recall('place');                        // a council, district, town or postcode chosen in the search box
  for (const group of ['types', 'beds']) {
    for (const b of $(group).querySelectorAll('button')) {
      b.classList.toggle('on', chosen[group].has(b.dataset.v));
      b.onclick = () => {
        chosen[group].has(b.dataset.v) ? chosen[group].delete(b.dataset.v) : chosen[group].add(b.dataset.v);
        b.classList.toggle('on');
        remember(group, [...chosen[group]]);
        refresh();
      };
    }
  }
  const saved = recall('filters') || {};
  for (const id of ['vmin', 'vmax', 'gap', 'since', 'sort']) {
    if (saved[id] != null) $(id).value = saved[id];
    $(id).addEventListener(id.startsWith('v') ? 'input' : 'change', () => {
      remember('filters', Object.fromEntries(['vmin', 'vmax', 'gap', 'since', 'sort'].map(k => [k, $(k).value])));
      later(refresh, id.startsWith('v') ? 500 : 0);
    });
  }
  $('odd').checked = !!recall('odd');
  $('odd').onchange = () => { remember('odd', $('odd').checked); refresh(); };
  const money = s => {
    s = s.replace(/[£,\s]/g, '').toLowerCase();
    const m = s.endsWith('k') ? 1e3 : s.endsWith('m') ? 1e6 : 1;
    const n = parseFloat(m > 1 ? s.slice(0, -1) : s);
    return isFinite(n) ? n * m : null;
  };
  function params() {
    const b = map.getBounds();
    const p = new URLSearchParams({bbox: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(x => x.toFixed(5)).join(','),
                                   zoom: map.getZoom(), sort: $('sort').value});
    if (chosen.types.size) p.set('types', [...chosen.types].join(','));
    if (chosen.beds.size) p.set('beds', [...chosen.beds].join(','));
    const vmin = money($('vmin').value), vmax = money($('vmax').value);
    if (vmin != null) p.set('vmin', vmin);
    if (vmax != null) p.set('vmax', vmax);
    if ($('gap').value) p.set('gap', $('gap').value);
    if ($('since').value) p.set('since', $('since').value);
    if ($('odd').checked) p.set('odd', '1');
    if (place) p.set('place', place.kind + ':' + place.code);
    if (tab === 'sale') p.set('salesort', $('salesort').value);
    if (tab === 'sale' && $('sized').checked) p.set('sized', '1');
    return p;
  }
  let timer = null;
  const later = (f, ms) => { clearTimeout(timer); timer = setTimeout(f, ms); };

  // ---------------------------------------------------------------- drawing
  let seq = 0, tab = 'view', viewHomes = [], saleHomes = [], picks = {title: '', homes: []}, keepList = false;
  const LEGEND = {view: tr('Model value vs last sale, at today\'s local prices'), sale: tr('Model value vs asking price, against the area\'s usual'),
                  saleRaw: tr('Model value vs asking price')};
  const byArea = () => $('salesort').value === 'area';
  async function refresh() {
    $('legend').firstElementChild.textContent = tab === 'sale' && !byArea() ? LEGEND.saleRaw : LEGEND[tab] || LEGEND.view;
    if (tab === 'sale') return refreshSale();
    const mine = ++seq, p = params(), sameList = keepList, summary = $('summary').textContent;
    keepList = false;
    remember('view', {lat: map.getCenter().lat, lon: map.getCenter().lng, zoom: map.getZoom()});
    $('summary').textContent = tr('Loading…');
    try {
      const [m, l] = await Promise.all([fetch('/api/map?' + p).then(r => r.json()),
                                        sameList ? {homes: viewHomes} : fetch('/api/list?' + p).then(r => r.json())]);
      if (mine !== seq) return;
      draw(m);
      if (sameList) { $('summary').textContent = summary; return; }
      viewHomes = l.homes;
      const total = m.level === 'homes' ? m.count : m.areas.reduce((s, a) => s + a.homes, 0);
      const label = $('sort').selectedOptions[0].textContent.toLowerCase();
      $('summary').textContent = (place ? tr('List: all of {place}. ', {place: placeName(place)}) : '') +
        tr('{n} homes match in view', {n: total.toLocaleString('en-GB')}) +
        (m.level === 'homes' && m.count > m.id.length ? tr(' (map shows {n})', {n: m.id.length.toLocaleString('en-GB')}) : '') +
        (m.level === 'areas' ? tr(' · zoom in to see each home') : '') + tr(' · list: top {n} by {label}', {n: viewHomes.length, label});
      if (tab === 'view') list(viewHomes);
    } catch (e) {
      if (mine === seq) $('summary').textContent = tr('Could not load: {e}', {e});
    }
  }
  function draw(m) {
    layer.clearLayers();
    if (m.level === 'areas') {
      const scale = map.getZoom() <= 9 ? 0.06 : map.getZoom() <= 12 ? 0.12 : 0.3;
      for (const a of m.areas) {
        L.circleMarker([a.lat, a.lon], {renderer, radius: Math.max(4, Math.min(28, Math.sqrt(a.homes) * scale)),
                                        fillColor: gapColour(a.gap) || MID, fillOpacity: 0.8, color: SURFACE, weight: 1.5})
          .bindTooltip(`<b>${esc(a.area)}</b><br>${tr('{n} homes · median value {v}', {n: a.homes.toLocaleString('en-GB'), v: short(a.value)})}<br>` +
                       (a.gap == null ? tr('none sold since 1995') : tr('median gap {g} ({n} sold)', {g: pct(a.gap), n: a.sold.toLocaleString('en-GB')})) +
                       (a.yld ? tr(' · yield {y}%', {y: a.yld.toFixed(1)}) : ''))
          .on('click', () => map.setView([a.lat, a.lon], map.getZoom() <= 12 ? 14 : 16))
          .addTo(layer);
      }
      return;
    }
    const r = map.getZoom() >= 17 ? 7 : 5, here = {};
    for (let i = 0; i < m.id.length; i++) here[m.lat[i] + ',' + m.lon[i]] = (here[m.lat[i] + ',' + m.lon[i]] || 0) + 1;
    for (let i = 0; i < m.id.length; i++) {
      const c = gapColour(m.gap[i]), n = here[m.lat[i] + ',' + m.lon[i]];
      L.circleMarker([m.lat[i], m.lon[i]], {renderer, radius: r, fillColor: c || SURFACE, fillOpacity: c ? 0.9 : 0.6,
                                             color: c ? SURFACE : colour('--muted'), weight: 1.5})
        .bindTooltip(n > 1 ? tr('{n} homes here · click for the list', {n}) :
                     `${TYPES[m.ptype[i]]} · ${short(m.value[i])}` + (m.gap[i] == null ? '' : ' · ' + pct(m.gap[i])))
        .on('click', e => n > 1 ? openHere(m.lat[i], m.lon[i]) : openHome(m.id[i], e.latlng))
        .addTo(layer);
    }
  }
  function list(homes, notes) {
    const ol = $('list');
    ol.innerHTML = homes.map((h, i) => `<li data-i="${i}">
      <div class="top"><span class="addr">${esc(address(h))}</span>${gapTag(h)}</div>
      <div class="meta">${esc(facts(h))}</div>
      <div class="money">${tr('Value {v}', {v: short(h.value)})}` + (h.last_price ? tr(" · sold {p} in {y} → {now} at today's prices", {p: gbp(h.last_price), y: h.last_date.slice(0, 4), now: short(h.last_price_now)}) : '') + `</div>
      <div class="money">${tr('Rent {r}/mo · yield {y}', {r: gbp(h.rent_month), y: h.yield_pct ? h.yield_pct.toFixed(1) + '%' : '–'})}</div>` +
      (h.note ? `<div class="note">${esc(h.note)}</div>` : '') + '</li>').join('') ||
      `<li class="meta">${tr('No homes match. Try fewer filters or zoom out.')}</li>`;
    for (const li of ol.querySelectorAll('li[data-i]')) {
      li.onclick = () => {
        const h = homes[+li.dataset.i];
        ol.querySelectorAll('li.on').forEach(x => x.classList.remove('on'));
        li.classList.add('on');
        keepList = true;                              // moving to the home keeps this list
        map.setView([h.lat, h.lon], Math.max(map.getZoom(), 17));
        openHome(h.id, L.latLng(h.lat, h.lon));
      };
    }
  }

  // ---------------------------------------------------------------- homes for sale (asking prices, if collected)
  const HOUSE = {T: tr('Terraced'), S: tr('Semi-detached'), D: tr('Detached'), H: tr('House')};
  const saleFacts = h => [h.subtype ? tr(h.subtype) : TYPES[h.ptype] || HOUSE[h.ptype], beds(h.beds), h.area_m2 ? Math.round(h.area_m2) + ' m²' : '',
                          h.tenure ? tr(title(h.tenure.replace(/_/g, ' '))) : ''].filter(Boolean).join(' · ');
  const saleFlags = h => [h.short_lease && 'short lease', h.shared_ownership && 'shared ownership', h.retirement && 'retirement',
                          h.cash_only && 'cash buyers only',
                          h.auction && 'auction', h.development && 'new home'].filter(Boolean).map(f => tr(f));
  const saleGap = h => byArea() ? h.rel_gap_pct : h.gap_pct;
  const pounds = v => (v > 0 ? '+' : v < 0 ? '−' : '') + short(Math.abs(v));
  const saleTag = (h, g = saleGap(h), money = $('salesort').value === 'pounds') => g == null
    ? `<span class="gap" style="--dot:transparent">${tr('no comparison')}</span>`
    : `<span class="gap" style="--dot:${gapColour(g)}">${money ? pounds(h.model_value - h.price) : pct(g)}</span>`;
  async function refreshSale() {
    const mine = ++seq, p = params(), sameList = keepList, summary = $('summary').textContent;
    keepList = false;
    remember('view', {lat: map.getCenter().lat, lon: map.getCenter().lng, zoom: map.getZoom()});
    $('summary').textContent = tr('Loading…');
    try {
      const s = await fetch('/api/listings?' + p).then(r => r.json());
      if (mine !== seq) return;
      layer.clearLayers();
      for (const h of s.homes) {
        const c = gapColour(saleGap(h));
        L.circleMarker([h.lat, h.lon], {renderer, radius: 7, fillColor: c || SURFACE, fillOpacity: 0.95,
                                        color: colour('--text-primary'), weight: 1.5})
          .bindTooltip(tr('Asking {p} · model {m}', {p: short(h.price), m: short(h.model_value)}) +
                       (saleGap(h) == null ? '' : ' · ' + pct(saleGap(h)) + (byArea() ? tr(' vs area') : '')))
          .on('click', e => openSale(h, e.latlng))
          .addTo(layer);
      }
      if (sameList) { $('summary').textContent = summary; return; }
      saleHomes = s.homes;
      $('summary').textContent = tr('{n} for sale in view', {n: s.count.toLocaleString('en-GB')}) +
        (s.count > s.homes.length ? tr(' (showing {n})', {n: s.homes.length.toLocaleString('en-GB')}) : '') +
        tr(' · sorted by {label}', {label: $('salesort').selectedOptions[0].textContent.replace(/^./, c => c.toLowerCase())}) +
        ($('sized').checked ? tr(' · floor area given only') : '') +
        ($('odd').checked ? '' : tr(' · left out: short leases, shared ownership, retirement, cash buyers only, auctions, new homes, '
                                    + 'and gaps beyond −50% or +100% (tick odd sales)'));
      saleList(saleHomes);
    } catch (e) {
      if (mine === seq) $('summary').textContent = tr('Could not load: {e}', {e});
    }
  }
  function saleList(homes) {
    const ol = $('list');
    ol.innerHTML = homes.map((h, i) => `<li data-i="${i}">
      <div class="top"><span class="addr">${esc(h.address)}</span>${saleTag(h)}</div>
      <div class="meta">${esc(saleFacts(h))}</div>
      <div class="money">${tr('Asking {p} · model {m}', {p: short(h.price), m: short(h.model_value)})}${h.gap_pct == null ? '' : ' (' + pct(h.gap_pct, 0) + ')'}</div>` +
      (saleFlags(h).length ? `<div class="note">${esc(saleFlags(h).join(', '))}</div>` : '') + '</li>').join('') ||
      `<li class="meta">${tr('Nothing for sale matches in view. Try fewer filters or move the map.')}</li>`;
    for (const li of ol.querySelectorAll('li[data-i]')) {
      li.onclick = () => {
        const h = homes[+li.dataset.i];
        ol.querySelectorAll('li.on').forEach(x => x.classList.remove('on'));
        li.classList.add('on');
        keepList = true;
        map.setView([h.lat, h.lon], Math.max(map.getZoom(), 16));
        openSale(h, L.latLng(h.lat, h.lon));
      };
    }
  }
  function openSale(h, latlng) {
    const ll = h.lat.toFixed(6) + '%2C' + h.lon.toFixed(6);
    const a = (href, text) => `<a href="${href}" target="_blank" rel="noopener">${text}</a>`;
    const home = esc(address({saon: h.home_saon, paon: h.home_paon, street: h.home_street, postcode: h.home_postcode}));
    const how = h.model_from === 'home' ? tr('Valued as {home}: same spot, type, bedrooms and size, so probably this home.', {home})
      : h.model_from ? tr("Valued with this listing's size, bedrooms and tenure, and the location and building details of "
                          + '{home} (nearest similar home, {d} m away).', {home, d: Math.round(h.home_dist)}) : '';
    L.popup({maxWidth: 400}).setLatLng(latlng).setContent(`<div class="pop">
      <h3>${esc(h.address)}</h3>
      <div class="meta">${esc(saleFacts(h))}${h.added_or_reduced ? ' · ' + esc(tr(h.added_or_reduced)) : ''}</div>
      <table><tr><td>${tr('Asking price')}</td><td class="num"><b>${gbp(h.price)}</b>${h.price_qualifier ? ' · ' + esc(tr(h.price_qualifier)) : ''}</td></tr>
      <tr><td>${tr('Model value, Sep 2026')}</td><td class="num">${h.model_value ? gbp(h.model_value) : '–'}</td></tr>
      ${h.model_lo ? `<tr><td>${tr('Likely range (80%)')}</td><td class="num">${tr('{lo} to {hi}', {lo: short(h.model_lo), hi: short(h.model_hi)})}</td></tr>` : ''}
      <tr><td>${tr('Model vs asking')}</td><td class="num">${pct(h.gap_pct)}</td></tr>
      <tr><td>${tr('Usual for listings in {d}', {d: esc(h.district)})}</td><td class="num">${pct(h.usual_gap)}</td></tr>
      <tr><td>${tr('Model minus asking')}</td><td class="num">${h.model_value ? pounds(h.model_value - h.price) : '–'}</td></tr>
      <tr><td>${tr("Against the area's usual")}</td><td class="num">${saleTag(h, h.rel_gap_pct, false)}</td></tr></table>
      ${saleFlags(h).length ? `<div class="warn">${esc(tr('Flagged: {f}', {f: saleFlags(h).join(', ')}))}</div>` : ''}
      ${how ? `<div class="meta">${how}</div>` : ''}
      <div class="warn">${tr('Lease length, condition and outlook are not in the model.')}</div>
      <div class="links"><span>${a(h.url, tr('Listing'))}</span>
        <span>Google: ${a(`https://www.google.com/maps/search/?api=1&query=${ll}`, tr('map'))}, ${a(`https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${ll}`, tr('Street View'))}</span></div>
      </div>`).openOn(map);
  }

  // ---------------------------------------------------------------- one home
  function links(h) {
    const pc = h.postcode, slug = pc.toLowerCase().replace(' ', '-'), ll = h.lat.toFixed(6) + '%2C' + h.lon.toFixed(6);
    const a = (href, text) => `<a href="${href}" target="_blank" rel="noopener">${text}</a>`;
    return `<div class="links">
      <span>Rightmove: ${a(`https://www.rightmove.co.uk/property-for-sale/search.html?searchLocation=${encodeURIComponent(pc)}&useLocationIdentifier=false&radius=0.25`, tr('for sale nearby'))},
        ${a(`https://www.rightmove.co.uk/house-prices/${slug}.html`, tr('sold prices'))}</span>
      <span>Zoopla: ${a(`https://www.zoopla.co.uk/for-sale/property/${slug}/?q=${encodeURIComponent(pc)}&radius=0.25`, tr('for sale nearby'))}</span>
      <span>Google: ${a(`https://www.google.com/maps/search/?api=1&query=${ll}`, tr('map'))}, ${a(`https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${ll}`, tr('Street View'))}</span>
    </div>`;
  }
  // Several homes at one point (a block of flats): a list to pick from, by number or by gap, with a number filter.
  async function openHere(lat, lon) {
    const latlng = L.latLng(lat, lon), p = params();
    p.set('lat', lat);
    p.set('lon', lon);
    const homes = (await fetch('/api/at?' + p).then(r => r.json())).homes;
    if (homes.length === 1) return openHome(homes[0].id, latlng);
    const line = h => address({...h, saon: null}), count = {};
    homes.forEach(h => { count[line(h)] = (count[line(h)] || 0) + 1; });
    const main = Object.keys(count).sort((a, b) => count[b] - count[a])[0];          // the building most of them are in
    const pcs = new Set(homes.map(h => h.postcode)).size;
    const label = h => {
      const a = h.saon && line(h) === main ? title(h.saon) : address(h);
      return a === h.postcode ? h.postcode + tr(' (no flat number)') : a + (pcs > 1 ? ', ' + h.postcode : '');
    };
    const gapKey = h => h.gap_pct == null || h.odd_sale ? -1 : Math.abs(h.gap_pct);
    let byGap = false;
    const box = document.createElement('div');
    box.className = 'pop';
    box.innerHTML = `<h3>${tr('{n} homes here', {n: homes.length})}</h3>
      <div class="meta">${esc([main === homes[0].postcode && pcs === 1 ? '' : main, pcs > 1 ? tr('{n} postcodes', {n: pcs}) : homes[0].postcode].filter(Boolean).join(', '))}</div>
      <div class="bar"><input placeholder="${tr('Flat or number')}" autocomplete="off">
        <span class="group"><button data-by="num" class="on">${tr('By number')}</button><button data-by="gap">${tr('Biggest gap')}</button></span></div>
      <ol class="stack"></ol>`;
    const find = box.querySelector('input'), ol = box.querySelector('ol');
    const render = () => {
      const t = find.value.trim().toLowerCase();
      const hit = /^\d+[a-z]?$/.test(t) ? new RegExp('(^|[^0-9a-z])' + t + '([^0-9a-z]|$)') : null;
      const rows = homes.filter(h => !t || (hit ? hit.test(label(h).toLowerCase()) : label(h).toLowerCase().includes(t)));
      if (byGap) rows.sort((a, b) => gapKey(b) - gapKey(a));
      ol.innerHTML = rows.map(h => `<li data-id="${esc(h.id)}"><span>${esc(label(h))}</span>
        <span class="meta">${esc(beds(h.beds))} · ${short(h.value)}</span>${gapTag(h)}</li>`).join('') ||
        `<li class="meta">${tr('None match.')}</li>`;
      box.querySelectorAll('button[data-by]').forEach(b => b.classList.toggle('on', (b.dataset.by === 'gap') === byGap));
    };
    const pop = L.popup({maxWidth: 420}).setLatLng(latlng).setContent(box);
    find.oninput = render;
    box.onclick = e => {
      const b = e.target.closest('button[data-by]'), li = e.target.closest('li[data-id]');
      if (b) { byGap = b.dataset.by === 'gap'; render(); }
      if (li) openHome(li.dataset.id, latlng, () => pop.openOn(map), homes.length);
    };
    render();
    pop.openOn(map);
    find.focus();
  }
  async function openHome(id, latlng, back, n) {
    const h = await fetch('/api/home/' + encodeURIComponent(id)).then(r => r.json());
    const warn = [];
    if (!h.exact) warn.push(tr('Placed at the centre of its postcode (no exact OS point).'));
    if (h.odd_sale) {
      warn.push(tr('Last sale looks below market: perhaps a part share (shared ownership), a discounted sale such as Right to Buy, '
                   + 'a sale between relatives, or a home bought in poor condition. The value leaves out this home\'s own sales.'));
      if (h.prev_price_now >= 1.4 * h.last_price_now) warn.push(tr("The sale before, in {y}, was {p} at today's local prices.", {y: h.prev_date.slice(0, 4), p: short(h.prev_price_now)}));
    }
    else if (h.last_date && +h.last_date.slice(0, 4) < 2005) warn.push(tr('Last sale was long ago: the gap may reflect work done since.'));
    else if (h.gap_pct > 40) warn.push(tr('Sold far below the model\'s value: check for a part share (shared ownership), a short lease, '
                                           + 'a sale between relatives, or work done since.'));
    if (h.last_new_build === 1 && h.gap_pct < -10) warn.push(tr('Bought new: new-build prices often include a premium that resales don\'t get.'));
    const since = v => ` <span class="meta">(${pct(100 * (v / h.last_price - 1))})</span>`;
    const kind = tr({F: 'flats', T: 'terraced houses', S: 'semi-detached houses', D: 'detached houses'}[h.ptype] || 'homes');
    const sale = h.last_price ? `<tr><td>${tr('Last sale')}</td><td class="num">${gbp(h.last_price)} · ${dmy(h.last_date)}${h.last_new_build === 1 ? tr(' · new build') : ''}</td></tr>
      <tr title="${tr('Moved to Sep 2026 with the local UK House Price Index for {kind}', {kind})}"><td>${tr("At today's local prices")}</td><td class="num">${gbp(h.last_price_now)}${since(h.last_price_now)}</td></tr>
      ${h.last_price_cpih ? `<tr title="${tr('Moved to Sep 2026 with consumer prices (ONS CPIH) instead')}"><td>${tr('Plus inflation (CPIH)')}</td><td class="num">${gbp(h.last_price_cpih)}${since(h.last_price_cpih)}</td></tr>` : ''}
      <tr><td>${tr('Gap (value vs local prices)')}</td><td class="num">${gapTag(h, true)}</td></tr>` : `<tr><td>${tr('Last sale')}</td><td class="num">${tr('no standard sale since 1995')}</td></tr>`;
    const pop = L.popup({maxWidth: 380}).setLatLng(latlng).setContent(`<div class="pop">
      ${back ? `<a href="#" class="back">${tr('← all {n} homes here', {n})}</a>` : ''}
      <h3>${esc(address(h))}${h.saon || h.paon ? ', ' + esc(h.postcode) : ''}</h3>
      <div class="meta">${esc(facts(h))}${h.beds_from_area ? tr(' · bedrooms from floor area') : ''}${h.floor != null && h.ptype === 'F' ? tr(' · floor {f}', {f: h.floor}) : ''}${h.duration === 'L' ? tr(' · leasehold') : h.duration === 'F' ? tr(' · freehold') : ''}</div>
      <table><tr><td>${tr('Model value, Sep 2026')}</td><td class="num"><b>${gbp(h.value)}</b></td></tr>
      ${h.value_lo ? `<tr><td>${tr('Likely range (80%)')}</td><td class="num">${tr('{lo} to {hi}', {lo: short(h.value_lo), hi: short(h.value_hi)})}</td></tr>` : ''}${sale}
      <tr><td>${tr('Rent (model)')}</td><td class="num">${tr('{r}/month · {y}% gross', {r: gbp(h.rent_month), y: h.yield_pct ? h.yield_pct.toFixed(1) : '–'})}</td></tr></table>
      ${warn.map(w => `<div class="warn">${esc(w)}</div>`).join('')}${links(h)}</div>`).openOn(map);
    if (back) pop.getElement().querySelector('.back').onclick = e => { e.preventDefault(); back(); };
  }

  // ---------------------------------------------------------------- search
  const q = $('q'), suggest = $('suggest');
  let found = [], pick = 0;
  const placeName = p => (p.kind === 'district' || p.kind === 'postcode' ? p.name : title(p.name)) + ' (' + KINDS[p.kind] + ')';
  const showPlace = () => {
    $('place').hidden = !place;
    if (place) $('place').firstElementChild.textContent = placeName(place);
  };
  $('place').querySelector('button').onclick = () => { place = null; remember('place', null); showPlace(); refresh(); };
  showPlace();
  const go = p => {                                   // the chosen place filters the list and the map until cleared
    suggest.hidden = true;
    q.value = '';
    if (p.kind === 'home') {                          // one home: go there and open it (a chosen place no longer applies)
      if (place) { place = null; remember('place', null); showPlace(); }
      map.setView([p.lat, p.lon], Math.max(map.getZoom(), 18), {animate: false});
      return openHome(p.code, L.latLng(p.lat, p.lon));
    }
    place = {kind: p.kind, code: p.code, name: p.name};
    remember('place', place);
    showPlace();
    map.fitBounds([[p.south, p.west], [p.north, p.east]], {maxZoom: 17});
    later(refresh, 300);
  };
  const show = () => {
    suggest.innerHTML = found.map((p, i) => `<li data-i="${i}" class="${i === pick ? 'on' : ''}">
      <span>${esc(p.kind === 'district' || p.kind === 'postcode' ? p.name : title(p.name))}</span>
      <small>${p.kind === 'home' ? esc([p.postcode, beds(p.beds), short(p.value)].filter(Boolean).join(' · '))
                                 : tr('{kind} · {n} homes', {kind: KINDS[p.kind], n: p.homes.toLocaleString('en-GB')})}</small></li>`).join('');
    suggest.hidden = !found.length;
    suggest.querySelectorAll('li').forEach(li => li.onmousedown = () => go(found[+li.dataset.i]));
  };
  let typing = null;                                  // its own timer: a map refresh must not cancel the lookup
  q.addEventListener('input', () => {
    clearTimeout(typing);
    typing = setTimeout(async () => {
      found = q.value.trim().length < 2 ? [] : await fetch('/api/places?q=' + encodeURIComponent(q.value)).then(r => r.json());
      pick = 0;
      show();
    }, 200);
  });
  q.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { pick = (pick + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % Math.max(found.length, 1); show(); e.preventDefault(); }
    if (e.key === 'Enter' && found.length) go(found[pick]);
    if (e.key === 'Escape') suggest.hidden = true;
  });
  q.addEventListener('blur', () => setTimeout(() => { suggest.hidden = true; }, 150));

  // ---------------------------------------------------------------- tabs and Claude's picks
  const tabs = document.querySelectorAll('#tabs button');
  const tabButton = t => document.querySelector(`#tabs button[data-tab="${t}"]`);
  $('salesort').value = recall('salesort') || 'area';
  if (!$('salesort').value) $('salesort').value = 'area';                 // a remembered sort that no longer exists
  $('salesort').onchange = () => { remember('salesort', $('salesort').value); refresh(); };
  $('sized').checked = !!recall('sized');
  $('sized').onchange = () => { remember('sized', $('sized').checked); refresh(); };
  const setTab = t => {
    tab = t;
    $('salesortbox').hidden = t !== 'sale';
    tabs.forEach(b => b.classList.toggle('on', b.dataset.tab === t));
    if (t === 'picks') {
      list(picks.homes);
      $('summary').textContent = tr('{title} · {n} homes', {title: picks.title, n: picks.homes.length});
    } else refresh();
  };
  tabs.forEach(b => b.onclick = () => setTab(b.dataset.tab));
  async function loadPicks(fly) {
    picks = await fetch('/api/picks').then(r => r.json());
    picksLayer.clearLayers();
    tabButton('picks').hidden = !picks.homes.length;
    for (const h of picks.homes) {
      L.circleMarker([h.lat, h.lon], {radius: 9, fillColor: (!h.odd_sale && gapColour(h.gap_pct)) || SURFACE, fillOpacity: 0.95,
                                      color: colour('--text-primary'), weight: 2.5})
        .bindTooltip('Claude: ' + esc(address(h)) + (h.note ? '<br>' + esc(h.note) : ''))
        .on('click', e => openHome(h.id, e.latlng)).addTo(picksLayer);
    }
    if (fly && picks.homes.length) {
      map.fitBounds(L.latLngBounds(picks.homes.map(h => [h.lat, h.lon])).pad(0.2), {maxZoom: 16});
      setTab('picks');
    } else if (!picks.homes.length && tab === 'picks') setTab('view');
  }

  // ---------------------------------------------------------------- keep in step with the server
  let version = null;
  async function poll() {
    try {
      const v = await (await fetch('/api/version')).json();
      $('down').hidden = true;
      if (version && v.v !== version.v) return location.reload();     // code changed
      if (version && v.data !== version.data) refresh();               // homes rebuilt
      tabButton('sale').hidden = !v.listings;                          // homes for sale, if collected
      if (version && v.listings !== version.listings && tab === 'sale') refresh();
      if (!version || v.picks !== version.picks) loadPicks(version !== null);
      version = v;
    } catch (e) { $('down').hidden = false; }
  }
  map.on('moveend', () => { if (tab !== 'picks') later(refresh, 250); });
  refresh();
  poll(); setInterval(poll, 4000);
})();
