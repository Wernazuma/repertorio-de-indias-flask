/* Thesaurus editor (local). Talks to transform/tesauro_editor.py. */
(function () {
  'use strict';

  const SECTIONS = ['encyclopedic:es', 'database:es', 'encyclopedic:en', 'database:en'];
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));

  const state = {
    concepts: [], categories: [], site: '', version: null,
    current: null,        // id being edited ('_new' for an unsaved new concept)
    origId: null,
    rel: { broader: [], sibling: [], related: [] },
    activeSec: 'encyclopedic:es',
    dirty: false,
    lastEditable: null,   // last focused contenteditable (section pane or bibliography text)
    savedRange: null,
  };

  // ------------------------------------------------------------------ api
  async function api(method, url, body) {
    const opt = { method, headers: {} };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    let data = null;
    try { data = await r.json(); } catch (e) { data = { errors: ['HTTP ' + r.status] }; }
    data._status = r.status;
    return data;
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  // ----------------------------------------- structured copy / cut / paste
  // Copying inside a section pane puts the editor's own HTML on the clipboard,
  // under a private type (CLIP_TYPE) and as text/html wrapped in a CLIP_ATTR div;
  // pasting it back (same or other section) keeps tables, lists, boxes, quotes,
  // headings, notes and links. Anything else pastes as plain text.
  const CLIP_TYPE = 'application/x-tesauro-html';
  const CLIP_ATTR = 'data-tesauro-clip';
  function ownClipboardHtml(cd) {
    const own = cd.getData(CLIP_TYPE);
    if (own) return own;
    const html = cd.getData('text/html');
    return html && html.indexOf(CLIP_ATTR) >= 0 ? html : '';
  }
  const KEEP = {   // editor vocabulary: tag -> allowed attributes
    P: [], H2: [], H3: [], H4: [], UL: [], OL: [], LI: [], TABLE: [], TR: [], TH: ['colspan', 'rowspan'],
    TD: ['colspan', 'rowspan'], BLOCKQUOTE: [], ASIDE: ['class'], B: [], I: [], U: [], MARK: [], SUP: [],
    SUB: [], CODE: [], Q: [], BR: [], A: ['data-kind', 'data-target', 'data-anchor'],
    SPAN: ['class', 'data-source', 'data-loc'], IMG: ['data-url', 'src', 'width', 'alt'],
    STRONG: [], EM: [],
  };
  const BLOCK_TAGS = new Set(['P', 'H2', 'H3', 'H4', 'UL', 'OL', 'TABLE', 'BLOCKQUOTE', 'ASIDE']);
  const INLINE_WRAP = new Set(['B', 'I', 'U', 'MARK', 'SUP', 'SUB', 'CODE', 'Q', 'A', 'SPAN', 'STRONG', 'EM']);

  function copyStructured(e, ed, isCut) {
    if (ed.classList.contains('bib-text')) return;
    const sel = window.getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const range = sel.getRangeAt(0);
    if (!ed.contains(range.commonAncestorContainer)) return;
    let frag = range.cloneContents();
    // a selection inside bold/link/note text keeps that markup
    let anc = range.commonAncestorContainer;
    if (anc.nodeType !== 1) anc = anc.parentNode;
    for (; anc && anc !== ed; anc = anc.parentNode) {
      if (!INLINE_WRAP.has(anc.tagName)) continue;
      const w = anc.cloneNode(false);
      w.appendChild(frag);
      frag = document.createDocumentFragment();
      frag.appendChild(w);
    }
    const box = document.createElement('div');
    box.appendChild(frag);
    e.clipboardData.setData(CLIP_TYPE, box.innerHTML);
    e.clipboardData.setData('text/html', '<div ' + CLIP_ATTR + '="1">' + box.innerHTML + '</div>');
    e.clipboardData.setData('text/plain', sel.toString());
    e.preventDefault();
    if (isCut) { document.execCommand('delete'); setDirty(true); markTabs(); }
  }

  function cleanNode(node) {                 // keep only the editor vocabulary
    for (const ch of Array.from(node.childNodes)) {
      if (ch.nodeType === 8) { ch.remove(); continue; }          // comments
      if (ch.nodeType !== 1) continue;
      cleanNode(ch);
      const allowed = KEEP[ch.tagName];
      if (!allowed) {                                            // unknown wrapper: keep its content
        if (/^(SCRIPT|STYLE|META|LINK|TITLE)$/.test(ch.tagName)) ch.remove();
        else ch.replaceWith(...Array.from(ch.childNodes));
        continue;
      }
      for (const a of Array.from(ch.attributes)) if (!allowed.includes(a.name)) ch.removeAttribute(a.name);
      if (ch.tagName === 'SPAN' && !ch.classList.contains('fn')) ch.replaceWith(...Array.from(ch.childNodes));
    }
  }

  function wrapLoose(nodes) {                // bare rows/cells/items and loose inline runs -> proper blocks
    const out = [];
    let run = null;
    const flush = () => {
      if (run && run.textContent.trim() || (run && run.querySelector('img'))) out.push(run);
      run = null;
    };
    for (const n of nodes) {
      const t = n.nodeType === 1 ? n.tagName : '';
      if (BLOCK_TAGS.has(t)) { flush(); out.push(n); continue; }
      if (t === 'TR' || t === 'TD' || t === 'TH') {
        let table = out.length && !run && out[out.length - 1].tagName === 'TABLE' && out[out.length - 1].dataset.loose
          ? out[out.length - 1] : null;
        if (!table) { flush(); table = document.createElement('table'); table.dataset.loose = '1'; out.push(table); }
        if (t === 'TR') table.appendChild(n);
        else {
          let tr = table.lastElementChild;
          if (!tr || !tr.dataset.loose) { tr = document.createElement('tr'); tr.dataset.loose = '1'; table.appendChild(tr); }
          tr.appendChild(n);
        }
        continue;
      }
      if (t === 'LI') {
        let list = out.length && !run && out[out.length - 1].dataset && out[out.length - 1].dataset.loose === 'ul'
          ? out[out.length - 1] : null;
        if (!list) { flush(); list = document.createElement('ul'); list.dataset.loose = 'ul'; out.push(list); }
        list.appendChild(n);
        continue;
      }
      if (!run) run = document.createElement('p');
      run.appendChild(n);
    }
    flush();
    out.forEach(n => n.querySelectorAll && [n, ...n.querySelectorAll('[data-loose]')].forEach(x => x.removeAttribute('data-loose')));
    return out;
  }

  function pasteStructured(ed, html) {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const body = doc.body;
    cleanNode(body);
    if (!body.textContent.trim() && !body.querySelector('img')) return false;
    const nodes = Array.from(body.childNodes).map(n => document.importNode(n, true));
    const sel = window.getSelection();
    if (!sel.rangeCount || !ed.contains(sel.getRangeAt(0).startContainer)) return false;
    if (!sel.isCollapsed) document.execCommand('delete');
    const range = sel.getRangeAt(0);
    const hasBlock = nodes.some(n => n.nodeType === 1 && (BLOCK_TAGS.has(n.tagName) || /^(TR|TD|TH|LI)$/.test(n.tagName)));
    let last;
    if (!hasBlock) {                           // inline content: insert at the caret
      const frag = document.createDocumentFragment();
      nodes.forEach(n => frag.appendChild(n));
      last = frag.lastChild;
      range.insertNode(frag);
    } else {
      const blocks = wrapLoose(nodes);
      // the block holding the caret: a paragraph/heading is split there; a table, list,
      // quote or box gets the pasted blocks after it
      let blk = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentNode;
      let splitable = null, holder = null;
      for (let n = blk; n && n !== ed; n = n.parentNode) {
        if (!splitable && /^(P|H2|H3|H4)$/.test(n.tagName) && (n.parentNode === ed || /^(ASIDE|BLOCKQUOTE)$/.test(n.parentNode.tagName))) splitable = n;
        if (n.parentNode === ed) holder = n;
      }
      const frag = document.createDocumentFragment();
      blocks.forEach(b => frag.appendChild(b));
      last = frag.lastChild;
      if (splitable) {
        const tail = document.createRange();
        tail.setStart(range.startContainer, range.startOffset);
        tail.setEnd(splitable, splitable.childNodes.length);
        const rest = splitable.cloneNode(false);
        rest.appendChild(tail.extractContents());
        const empty = x => !x.textContent.trim() && !x.querySelector('img');
        splitable.after(frag);
        if (!empty(rest)) last.after(rest);
        if (empty(splitable)) splitable.remove();
      } else if (holder) {
        holder.after(frag);
      } else if (range.startContainer === ed) {
        ed.insertBefore(frag, ed.childNodes[range.startOffset] || null);
      } else {
        ed.appendChild(frag);
      }
    }
    if (last) {
      const r = document.createRange();
      if (last.parentNode && last.nodeType === 1 && BLOCK_TAGS.has(last.tagName)) { r.selectNodeContents(last); r.collapse(false); }
      else if (last.parentNode) { r.setStartAfter(last); r.collapse(true); }
      sel.removeAllRanges();
      sel.addRange(r);
    }
    return true;
  }

  function fold(s) { return String(s || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase(); }
  function slugify(s) { return fold(s).trim().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, ''); }
  function labelOf(id) { const c = state.concepts.find(x => x.id === id); return c ? c.es : null; }

  // ------------------------------------------------------------ messages
  function msg(text, kind) {
    const box = $('#messages');
    box.innerHTML = '';
    if (!text) return;
    const items = Array.isArray(text) ? text : [text];
    items.forEach(t => {
      const d = document.createElement('div');
      d.className = 'msg ' + (kind || 'ok');
      d.textContent = t;
      box.appendChild(d);
    });
    if (kind === 'ok') setTimeout(() => { if (box.firstChild && box.firstChild.className === 'msg ok') box.innerHTML = ''; }, 4000);
  }

  function setDirty(v) {
    state.dirty = v;
    $('#dirty').hidden = !v;
  }

  // --------------------------------------------------------------- list
  async function loadList() {
    const d = await api('GET', '/api/concepts');
    state.concepts = d.concepts;
    state.categories = d.categories;
    state.site = d.site;
    state.version = d.version;
    const sel = $('#cat-filter');
    const keep = sel.value;
    sel.length = 1;
    d.categories.forEach(c => sel.add(new Option(c.es + ' (' + c.code + ')', c.code)));
    sel.value = keep;
    const checked = $$('input[name=cat]:checked').map(cb => cb.value);
    buildCategoryChecks();
    $$('input[name=cat]').forEach(cb => { cb.checked = checked.includes(cb.value); });
    let dl = $('#concept-ids');
    if (!dl) { dl = document.createElement('datalist'); dl.id = 'concept-ids'; document.body.appendChild(dl); }
    dl.innerHTML = state.concepts.map(c => '<option value="' + esc(c.id) + '">' + esc(c.es) + '</option>').join('');
    renderList();
  }

  function renderList() {
    const q = fold($('#search').value);
    const cat = $('#cat-filter').value;
    const ul = $('#concept-list');
    ul.innerHTML = '';
    state.concepts.forEach(c => {
      if (q && !(fold(c.es).includes(q) || c.id.includes(q) || fold(c.en).includes(q))) return;
      if (cat && !c.categories.includes(cat)) return;
      const li = document.createElement('li');
      li.dataset.id = c.id;
      li.className = (c.id === state.current ? 'active ' : '') + (c.has_text ? '' : 'stub ') + (c.status === 'draft' ? 'draft' : '');
      li.innerHTML = '<span class="lab">' + esc(c.es) + '</span><span class="cid">' + esc(c.id) + '</span>';
      li.title = c.has_text ? c.id : c.id + ' (sin texto)';
      li.onclick = () => openConcept(c.id);
      ul.appendChild(li);
    });
  }

  function buildCategoryChecks() {
    $('#categories').innerHTML = state.categories.map(c =>
      '<label title="' + esc(c.en) + '"><input type="checkbox" name="cat" value="' + c.code + '"> ' + esc(c.es) +
      ' <small style="opacity:.6">' + c.code + '</small></label>').join('');
  }

  // ------------------------------------------------------------- concept
  function confirmLeave() {
    return !state.dirty || confirm('Hay cambios sin guardar. ¿Descartarlos?');
  }

  async function openConcept(id) {
    if (id === state.current) return;
    if (!confirmLeave()) return;
    const d = await api('GET', '/api/concept/' + encodeURIComponent(id));
    if (d._status !== 200) { msg(d.error || 'error', 'error'); return; }
    fill(d);
  }

  function fill(d) {
    state.current = d.id;
    state.origId = d.id;
    state.version = d.version || state.version;
    $('#empty').hidden = true;
    $('#form').hidden = false;
    const f = $('#form');
    f.id.value = d.id === '_new' ? '' : d.id;
    f.status.value = d.status || 'published';
    f.label_es.value = (d.labels && d.labels.es) || '';
    f.label_en.value = (d.labels && d.labels.en) || '';
    f.alt_es.value = (d.alt_labels || []).filter(a => a.lang === 'es').map(a => a.text).join('; ');
    f.alt_en.value = (d.alt_labels || []).filter(a => a.lang === 'en').map(a => a.text).join('; ');
    $$('input[name=cat]').forEach(cb => { cb.checked = (d.categories || []).includes(cb.value); });
    state.rel = { broader: (d.broader || []).slice(), sibling: (d.sibling || []).slice(), related: (d.related || []).slice() };
    ['broader', 'sibling', 'related'].forEach(renderTags);
    const der = [];
    if ((d.derived_children || []).length) der.push('Hijos (derivados): ' + d.derived_children.map(x => labelOf(x) || x).join(', '));
    if ((d.derived_siblings || []).length) der.push('Hermanos por padre común: ' + d.derived_siblings.map(x => labelOf(x) || x).join(', '));
    if ((d.referenced_by || []).length) der.push('Enlazado desde: ' + d.referenced_by.join(', '));
    $('#derived').textContent = der.join(' · ');
    SECTIONS.forEach(k => { editorFor(k).innerHTML = (d.sections && d.sections[k]) || ''; });
    markTabs();
    showSection(state.activeSec);
    $('#biblio').innerHTML = '';
    (d.bibliography || []).forEach(addBiblioRow);
    $('#title').textContent = f.label_es.value || '(nuevo concepto)';
    $('#btn-site').href = state.site + '/apps/enciclopedia/tesauro/' + encodeURIComponent(d.id);
    $('#btn-site').hidden = d.id === '_new';
    $('#btn-delete').hidden = d.id === '_new';
    $('#btn-raw').hidden = d.id === '_new';
    msg('');
    setDirty(d.id === '_new');
    renderList();
    if (!$('#preview-pane').hidden) refreshPreview();
  }

  function collect() {
    const f = $('#form');
    const alts = [];
    f.alt_es.value.split(';').map(s => s.trim()).filter(Boolean).forEach(t => alts.push({ text: t, lang: 'es' }));
    f.alt_en.value.split(';').map(s => s.trim()).filter(Boolean).forEach(t => alts.push({ text: t, lang: 'en' }));
    const sections = {};
    SECTIONS.forEach(k => { sections[k] = editorFor(k).innerHTML; });
    const bib = $$('#biblio > li').map(li => li._get());
    return {
      id: f.id.value.trim(), status: f.status.value,
      labels: { es: f.label_es.value.trim(), en: f.label_en.value.trim() },
      alt_labels: alts,
      categories: $$('input[name=cat]:checked').map(cb => cb.value),
      broader: state.rel.broader, sibling: state.rel.sibling, related: state.rel.related,
      sections, bibliography: bib, version: state.version, orig_id: state.origId,
    };
  }

  async function save() {
    if (!state.current) return;
    const d = collect();
    if (!d.id) { msg('Falta el ID.', 'error'); return; }
    if (!d.labels.es) { msg('Falta la etiqueta en español.', 'error'); return; }
    if (state.origId !== '_new' && d.id !== state.origId &&
        !confirm('Cambiar el ID de "' + state.origId + '" a "' + d.id + '"? Todos los enlaces a este concepto se actualizarán.')) return;
    const r = await api('POST', '/api/concept/' + encodeURIComponent(state.origId), d);
    if (!r.ok) { msg(['No guardado:'].concat(r.errors || []), 'error'); return; }
    state.version = r.version;
    const lines = ['Guardado en data/tesauro.xml.'];
    if (r.renamed_refs) lines.push(r.renamed_refs + ' enlace(s) actualizados al nuevo ID.');
    setDirty(false);
    state.current = null;
    await loadList();
    const d2 = await api('GET', '/api/concept/' + encodeURIComponent(r.id));
    fill(d2);
    msg(lines, 'ok');
    if ((r.warnings || []).length) {
      const box = $('#messages');
      const w = document.createElement('div');
      w.className = 'msg warn';
      w.textContent = 'Avisos:\n' + r.warnings.map(x => x.replace(/^concept [^:]+: /, '')).join('\n');
      box.appendChild(w);
    }
  }

  async function del() {
    if (!confirm('¿Borrar el concepto "' + state.origId + '" de tesauro.xml? (Se puede recuperar con git mientras no se haya confirmado el cambio.)')) return;
    const r = await api('DELETE', '/api/concept/' + encodeURIComponent(state.origId) + '?version=' + encodeURIComponent(state.version));
    if (!r.ok) { msg(['No borrado:'].concat(r.errors || []), 'error'); return; }
    setDirty(false);
    state.current = null;
    $('#form').hidden = true;
    $('#empty').hidden = false;
    await loadList();
  }

  function newConcept() {
    if (!confirmLeave()) return;
    const label = prompt('Etiqueta (español) del nuevo concepto:');
    if (!label) return;
    let id = slugify(label);
    while (state.concepts.some(c => c.id === id)) id = prompt('El ID "' + id + '" ya existe (homónimo). Elija otro ID:', id + '_2') || '';
    if (!id) return;
    fill({ id: '_new', status: 'published', labels: { es: label }, sections: {}, bibliography: [] });
    $('#form').id.value = id;
  }

  // ---------------------------------------------------------- relations
  function renderTags(rel) {
    const box = $('.tags[data-rel="' + rel + '"]');
    box.innerHTML = '';
    state.rel[rel].forEach((id, i) => {
      const t = document.createElement('span');
      const lab = labelOf(id);
      t.className = 'tag' + (lab ? '' : ' bad');
      t.title = id;
      t.innerHTML = esc(lab || id + ' (no existe)') + '<button type="button" title="Quitar">×</button>';
      t.querySelector('button').onclick = () => { state.rel[rel].splice(i, 1); renderTags(rel); setDirty(true); };
      box.appendChild(t);
    });
    const inp = document.createElement('input');
    inp.setAttribute('list', 'concept-ids');
    inp.placeholder = 'añadir (ID o nombre)…';
    const add = () => {
      let v = inp.value.trim();
      if (!v) return;
      if (!state.concepts.some(c => c.id === v)) {
        const m = state.concepts.find(c => fold(c.es) === fold(v));
        if (m) v = m.id; else { inp.style.outline = '2px solid var(--danger)'; return; }
      }
      if (v === $('#form').id.value.trim()) { inp.value = ''; return; }
      if (!state.rel[rel].includes(v)) { state.rel[rel].push(v); setDirty(true); }
      renderTags(rel);
      $('.tags[data-rel="' + rel + '"] input').focus();
    };
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); add(); } });
    inp.addEventListener('change', add);
    box.appendChild(inp);
  }

  // ------------------------------------------------------- rich editors
  function editorFor(key) {
    let ed = document.querySelector('.rich[data-sec="' + key + '"]');
    if (!ed) {
      ed = document.createElement('div');
      ed.className = 'rich';
      ed.dataset.sec = key;
      ed.contentEditable = 'true';
      ed.spellcheck = true;
      ed.lang = key.endsWith(':en') ? 'en' : 'es';
      ed.dataset.placeholder = key.startsWith('database') ? 'Cómo se usa el término en la base de datos…' : 'Texto enciclopédico…';
      ed.hidden = true;
      wireEditable(ed);
      $('#editors').appendChild(ed);
    }
    return ed;
  }

  function wireEditable(ed) {
    ed.addEventListener('input', () => { setDirty(true); markTabs(); });
    ed.addEventListener('focus', () => { state.lastEditable = ed; });
    ed.addEventListener('copy', e => copyStructured(e, ed, false));
    ed.addEventListener('cut', e => copyStructured(e, ed, true));
    ed.addEventListener('paste', e => {              // paste as plain text (no foreign styles)
      e.preventDefault();
      const cd = e.clipboardData || window.clipboardData;
      // content copied from this editor keeps its structure (tables, lists, boxes, notes, links)
      const own = !ed.classList.contains('bib-text') && ownClipboardHtml(cd);
      if (own && pasteStructured(ed, own)) { setDirty(true); markTabs(); return; }
      const text = cd.getData('text/plain');
      if (ed.classList.contains('bib-text')) { document.execCommand('insertText', false, text.replace(/\s*\n\s*/g, ' ')); return; }
      const paras = text.replace(/\r/g, '').split(/\n\s*\n/);
      if (paras.length === 1) { document.execCommand('insertText', false, text); return; }
      document.execCommand('insertHTML', false, paras.map(p => '<p>' + esc(p).replace(/\n/g, '<br>') + '</p>').join(''));
    });
    ed.addEventListener('click', e => {
      if (e.target.tagName === 'A') e.preventDefault();
      updateContext();
    });
    ed.addEventListener('keyup', updateContext);
  }

  function showSection(key) {
    state.activeSec = key;
    SECTIONS.forEach(k => { editorFor(k).hidden = k !== key; });
    $$('#section-tabs button').forEach(b => b.classList.toggle('active', b.dataset.sec === key));
    state.lastEditable = editorFor(key);
    updateContext();
  }

  function markTabs() {
    $$('#section-tabs button').forEach(b => {
      b.classList.toggle('has-text', editorFor(b.dataset.sec).textContent.trim().length > 0);
    });
  }

  // selection helpers
  function currentRange() {
    const sel = window.getSelection();
    if (sel.rangeCount) {
      const r = sel.getRangeAt(0);
      const host = editableOf(r.commonAncestorContainer);
      if (host) { state.savedRange = r.cloneRange(); state.lastEditable = host; return r; }
    }
    return state.savedRange;
  }
  function restoreRange() {
    const r = state.savedRange;
    if (!r) return null;
    const host = editableOf(r.commonAncestorContainer);
    if (!host) return null;
    host.focus();
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
    return r;
  }
  function editableOf(node) {
    let n = node && (node.nodeType === 1 ? node : node.parentNode);
    while (n && n !== document.body) {
      if (n.classList && (n.classList.contains('rich') || n.classList.contains('bib-text'))) return n;
      n = n.parentNode;
    }
    return null;
  }
  function closestIn(node, selector) {
    const host = editableOf(node);
    let n = node && (node.nodeType === 1 ? node : node.parentNode);
    while (n && n !== host) {
      if (n.matches && n.matches(selector)) return n;
      n = n.parentNode;
    }
    return null;
  }
  function blockOf(node) { return closestIn(node, 'p,h1,h2,h3,h4,h5,h6,li,td,th,div:not(.rich)') || editableOf(node); }

  document.addEventListener('selectionchange', () => {
    const sel = window.getSelection();
    if (sel.rangeCount && editableOf(sel.getRangeAt(0).commonAncestorContainer)) {
      state.savedRange = sel.getRangeAt(0).cloneRange();
      updateContext();
    }
  });

  function wrapInline(el) {
    const r = restoreRange();
    if (!r || r.collapsed) { alert('Seleccione primero el texto.'); return null; }
    if (blockOf(r.startContainer) !== blockOf(r.endContainer)) { alert('Seleccione texto dentro de un solo párrafo.'); return null; }
    el.appendChild(r.extractContents());
    r.insertNode(el);
    const sel = window.getSelection();
    const nr = document.createRange();
    nr.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(nr);
    state.savedRange = nr.cloneRange();
    afterEdit();
    return el;
  }

  function insertNodeAtCaret(node, selectInside) {
    const r = restoreRange();
    if (!r) { alert('Coloque primero el cursor en el texto.'); return; }
    r.deleteContents();
    r.insertNode(node);
    const nr = document.createRange();
    if (selectInside) nr.selectNodeContents(node); else { nr.setStartAfter(node); nr.collapse(true); }
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(nr);
    state.savedRange = nr.cloneRange();
    afterEdit();
  }

  function unwrap(el) {
    const p = el.parentNode;
    while (el.firstChild) p.insertBefore(el.firstChild, el);
    p.removeChild(el);
    afterEdit();
  }

  function afterEdit() {
    setDirty(true);
    markTabs();
    updateContext();
  }

  // ------------------------------------------------------------ toolbar
  async function command(cmd) {
    const r = restoreRange();
    const host = state.lastEditable;
    const isBib = host && host.classList.contains('bib-text');
    const blockCmds = ['p', 'h2', 'h3', 'h4', 'ul', 'ol', 'quote', 'box', 'table', 'image', 'note'];
    if (isBib && blockCmds.includes(cmd)) { alert('En una cita bibliográfica solo hay formato de texto y enlaces.'); return; }
    switch (cmd) {
      case 'p': case 'h2': case 'h3': case 'h4':
        if (r && closestIn(r.startContainer, 'li,td,th')) { alert('Los títulos no pueden ir dentro de listas o tablas.'); return; }
        document.execCommand('formatBlock', false, '<' + cmd + '>');
        break;
      case 'bold': case 'italic': case 'underline': case 'superscript':
        document.execCommand(cmd);
        break;
      case 'mark': {
        const m = r && closestIn(r.startContainer, 'mark');
        if (m) unwrap(m); else wrapInline(document.createElement('mark'));
        break;
      }
      case 'clear':
        document.execCommand('removeFormat');
        if (r) $$('mark', host).filter(m => r.intersectsNode(m)).forEach(unwrap);
        break;
      case 'ul': document.execCommand('insertUnorderedList'); break;
      case 'ol': document.execCommand('insertOrderedList'); break;
      case 'quote': {
        const q = r && closestIn(r.startContainer, 'blockquote');
        if (q) unwrap(q); else document.execCommand('formatBlock', false, '<blockquote>');
        break;
      }
      case 'box': toggleBox(); break;
      case 'table': {
        const t = document.createElement('table');
        t.innerHTML = '<tr><th>Encabezado</th><th>Encabezado</th></tr><tr><td>…</td><td>…</td></tr>';
        insertBlock(t);
        break;
      }
      case 'image': {
        const url = prompt('Ruta de la imagen, relativa a data/tesauro/ (p.ej. hgis/db.jpeg), o URL completa:');
        if (!url) return;
        const w = prompt('Ancho en píxeles (vacío = tamaño original):', '300');
        const img = document.createElement('img');
        img.dataset.url = url;
        img.src = /^(https?:)?\/\//.test(url) || url.startsWith('/') ? url : '/media/' + url;
        if (w && /^\d+$/.test(w)) img.setAttribute('width', w);
        img.alt = '';
        insertNodeAtCaret(img, false);
        break;
      }
      case 'note': {
        // The note goes right AFTER the selection / caret (its marker sits there);
        // the selected text stays in the running text.
        if (r && closestIn(r.startContainer, 'span.fn')) { alert('Ya está dentro de una nota.'); return; }
        if (r && !r.collapsed) { r.collapse(false); state.savedRange = r.cloneRange(); restoreRange(); }
        const sp = document.createElement('span');
        sp.className = 'fn';
        sp.textContent = 'texto de la nota';
        insertNodeAtCaret(sp, true);
        break;
      }
      case 'link-concept': case 'link-territory': case 'link-place': case 'link-source': {
        const kind = cmd.slice(5);
        const existing = r && closestIn(r.startContainer, 'a');
        const pick = await picker(kind);
        if (!pick) { restoreRange(); return; }
        restoreRange();
        setLink(existing, kind, pick.id, pick.label);
        break;
      }
      case 'link-url': {
        const existing = r && closestIn(r.startContainer, 'a');
        const url = prompt('URL (https://…):', existing && existing.dataset.kind === 'url' ? existing.dataset.target : 'https://');
        if (!url || url === 'https://') return;
        restoreRange();
        setLink(existing, 'url', url, url);
        break;
      }
    }
    afterEdit();
  }

  function setLink(existing, kind, target, label) {
    if (existing) {
      existing.dataset.kind = kind;
      existing.dataset.target = target;
      delete existing.dataset.anchor;
      afterEdit();
      return;
    }
    const a = document.createElement('a');
    a.dataset.kind = kind;
    a.dataset.target = target;
    const r = state.savedRange;
    if (r && !r.collapsed) wrapInline(a);
    else { a.textContent = label; insertNodeAtCaret(a, false); }
  }

  function topBlock(node, host) {
    let n = node.nodeType === 1 ? node : node.parentNode;
    while (n && n.parentNode !== host) n = n.parentNode;
    return n;
  }

  function insertBlock(el) {
    const r = restoreRange();
    const host = state.lastEditable;
    if (!r || !host || !host.classList.contains('rich')) { alert('Coloque primero el cursor en el texto.'); return; }
    const top = topBlock(r.startContainer, host);
    if (top && top.parentNode === host) host.insertBefore(el, top.nextSibling); else host.appendChild(el);
    if (!el.nextSibling) { const p = document.createElement('p'); p.innerHTML = '<br>'; host.appendChild(p); }
  }

  function toggleBox() {
    const r = restoreRange();
    const host = state.lastEditable;
    if (!r || !host) return;
    const inBox = closestIn(r.startContainer, 'aside');
    if (inBox) { unwrap(inBox); return; }
    if (closestIn(r.startContainer, 'blockquote')) { alert('No se puede poner una caja dentro de una cita.'); return; }
    let a = topBlock(r.startContainer, host), b = topBlock(r.endContainer, host);
    if (!a) {                                   // caret directly in the editor: wrap a new paragraph
      const p = document.createElement('p'); p.innerHTML = '<br>'; host.appendChild(p); a = b = p;
    }
    if ((a && /^H[1-6]$/.test(a.tagName)) || (b && /^H[1-6]$/.test(b.tagName))) { alert('Los títulos no pueden ir dentro de una caja.'); return; }
    const box = document.createElement('aside');
    box.className = 'box';
    host.insertBefore(box, a);
    let n = a;
    while (n) {
      const next = n.nextSibling;
      box.appendChild(n);
      if (n === b) break;
      n = next;
    }
  }

  // ------------------------------------------------------- context bar
  function updateContext() {
    const ctx = $('#context');
    const r = state.savedRange;
    if (!r || !editableOf(r.commonAncestorContainer)) { ctx.innerHTML = ''; return; }
    const node = r.startContainer;
    const parts = [];
    ctx.innerHTML = '';
    const a = closestIn(node, 'a');
    const fn = closestIn(node, 'span.fn');
    const cell = closestIn(node, 'td,th');
    const img = node.nodeType === 1 && node.childNodes[r.startOffset] && node.childNodes[r.startOffset].tagName === 'IMG'
      ? node.childNodes[r.startOffset] : null;
    if (a) parts.push(linkContext(a));
    if (fn) parts.push(noteContext(fn));
    if (cell) parts.push(tableContext(cell));
    if (img) parts.push(imageContext(img));
    parts.forEach(p => ctx.appendChild(p));
  }

  function el(tag, attrs, text) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => { if (k === 'onclick') e.onclick = v; else e.setAttribute(k, v); });
    if (text != null) e.textContent = text;
    return e;
  }

  function linkContext(a) {
    const wrap = el('span');
    const names = { concept: 'concepto', territory: 'territorio', place: 'lugar', source: 'fuente', url: 'URL', missing: 'enlace roto (destino antiguo)' };
    const k = a.dataset.kind || 'url';
    let tgt = a.dataset.target || '';
    if (k === 'concept') tgt = (labelOf(tgt) || tgt + ' (no existe)') + ' [' + a.dataset.target + ']';
    wrap.appendChild(el('span', {}, 'Enlace a ' + names[k] + ': ' + tgt));
    if (k === 'concept') {
      const anc = el('input', { placeholder: 'ancla (título)', size: 14, title: 'Texto del título al que salta el enlace (opcional)' });
      anc.value = a.dataset.anchor || '';
      anc.oninput = () => { if (anc.value) a.dataset.anchor = anc.value; else delete a.dataset.anchor; setDirty(true); };
      wrap.appendChild(anc);
    }
    const kinds = [['concept', '→ Concepto'], ['territory', '→ Territorio'], ['place', '→ Lugar'], ['source', '→ Fuente']];
    kinds.forEach(([kk, lab]) => wrap.appendChild(el('button', { type: 'button', onclick: async () => {
      const p = await picker(kk); if (p) { a.dataset.kind = kk; a.dataset.target = p.id; delete a.dataset.anchor; afterEdit(); }
    } }, lab)));
    wrap.appendChild(el('button', { type: 'button', onclick: () => unwrap(a) }, 'Quitar enlace'));
    return wrap;
  }

  function noteContext(fn) {
    const wrap = el('span');
    wrap.appendChild(el('span', {}, 'Nota al pie · fuente:'));
    const src = el('span', { class: 'src-id' }, fn.dataset.source || '—');
    wrap.appendChild(src);
    wrap.appendChild(el('button', { type: 'button', onclick: async () => {
      const p = await picker('source'); if (p) { fn.dataset.source = p.id; afterEdit(); }
    } }, fn.dataset.source ? 'cambiar' : 'elegir fuente'));
    if (fn.dataset.source) {
      wrap.appendChild(el('button', { type: 'button', onclick: () => { delete fn.dataset.source; delete fn.dataset.loc; afterEdit(); } }, 'quitar fuente'));
      const loc = el('input', { placeholder: 'p. 47', size: 8, title: 'Página / localización' });
      loc.value = fn.dataset.loc || '';
      loc.oninput = () => { fn.dataset.loc = loc.value; setDirty(true); };
      wrap.appendChild(el('span', {}, 'loc:'));
      wrap.appendChild(loc);
    }
    wrap.appendChild(el('button', { type: 'button', onclick: () => {
      if (confirm('¿Quitar la nota? Su texto pasa al texto normal.')) unwrap(fn);
    } }, 'Quitar nota'));
    return wrap;
  }

  function tableContext(cell) {
    const wrap = el('span');
    const row = cell.parentNode, table = cell.closest('table');
    const idx = Array.from(row.children).indexOf(cell);
    wrap.appendChild(el('span', {}, 'Tabla:'));
    const btn = (t, f) => wrap.appendChild(el('button', { type: 'button', onclick: () => { f(); afterEdit(); } }, t));
    btn('+ fila', () => {
      const nr = document.createElement('tr');
      Array.from(row.children).forEach(() => { const td = document.createElement('td'); td.innerHTML = '<br>'; nr.appendChild(td); });
      row.parentNode.insertBefore(nr, row.nextSibling);
    });
    btn('+ columna', () => {
      $$('tr', table).forEach(tr => {
        const ref = tr.children[idx];
        const c = document.createElement(ref && ref.tagName === 'TH' ? 'th' : 'td');
        c.innerHTML = '<br>';
        tr.insertBefore(c, ref ? ref.nextSibling : null);
      });
    });
    btn('− fila', () => { if ($$('tr', table).length > 1) row.remove(); else table.remove(); });
    btn('− columna', () => { $$('tr', table).forEach(tr => { if (tr.children[idx]) tr.children[idx].remove(); }); });
    btn(cell.tagName === 'TH' ? 'celda normal' : 'celda de encabezado', () => {
      const n = document.createElement(cell.tagName === 'TH' ? 'td' : 'th');
      n.innerHTML = cell.innerHTML;
      cell.replaceWith(n);
    });
    btn('Borrar tabla', () => { if (confirm('¿Borrar la tabla?')) table.remove(); });
    return wrap;
  }

  function imageContext(img) {
    const wrap = el('span');
    wrap.appendChild(el('span', {}, 'Imagen ' + img.dataset.url + ' · ancho:'));
    const w = el('input', { size: 5 });
    w.value = img.getAttribute('width') || '';
    w.oninput = () => { if (/^\d+$/.test(w.value)) img.setAttribute('width', w.value); else img.removeAttribute('width'); setDirty(true); };
    wrap.appendChild(w);
    const alt = el('input', { placeholder: 'texto alternativo', size: 18 });
    alt.value = img.alt || '';
    alt.oninput = () => { img.alt = alt.value; setDirty(true); };
    wrap.appendChild(alt);
    wrap.appendChild(el('button', { type: 'button', onclick: () => { img.remove(); afterEdit(); } }, 'Quitar imagen'));
    return wrap;
  }

  // --------------------------------------------------------------- picker
  function picker(kind) {
    const dlg = $('#picker');
    const titles = { concept: 'Enlace a un concepto', territory: 'Enlace a un territorio', place: 'Enlace a un lugar', source: 'Elegir una fuente (tabla de fuentes)' };
    $('#picker-title').textContent = titles[kind];
    const q = $('#picker-q');
    const ul = $('#picker-results');
    q.value = '';
    ul.innerHTML = '';
    $('#picker-extra').innerHTML = '';
    let results = [], sel = 0, timer = null;
    return new Promise(resolve => {
      const done = v => { dlg.close(); q.oninput = q.onkeydown = null; resolve(v); };
      const draw = () => {
        ul.innerHTML = '';
        results.forEach((it, i) => {
          const li = document.createElement('li');
          li.className = i === sel ? 'sel' : '';
          li.innerHTML = (kind === 'source' ? (it.html || esc(it.label)) : esc(it.label)) + ' <small>' + esc(it.id) + '</small>';
          li.onclick = () => done(it);
          ul.appendChild(li);
        });
      };
      const search = async () => {
        const v = q.value.trim();
        if (kind === 'concept') {
          const f = fold(v);
          results = state.concepts.filter(c => !f || fold(c.es).includes(f) || c.id.includes(f) || fold(c.en).includes(f))
            .slice(0, 40).map(c => ({ id: c.id, label: c.es }));
        } else {
          if (v.length < 2) { results = []; draw(); return; }
          results = await api('GET', '/api/search/' + kind + '?q=' + encodeURIComponent(v));
          delete results._status;
          results = Array.from(results);
        }
        sel = 0;
        draw();
      };
      q.oninput = () => { clearTimeout(timer); timer = setTimeout(search, kind === 'concept' ? 0 : 250); };
      q.onkeydown = e => {
        if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, results.length - 1); draw(); e.preventDefault(); }
        else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
        else if (e.key === 'Enter') { e.preventDefault(); if (results[sel]) done(results[sel]); }
        else if (e.key === 'Escape') { e.preventDefault(); done(null); }
      };
      $('#picker-cancel').onclick = () => done(null);
      dlg.onclose = () => resolve(null);
      dlg.showModal();
      q.focus();
      if (kind === 'concept') search();
      else $('#picker-extra').textContent = 'Escriba al menos 2 letras (nombre, autor, título, año o ID).';
    });
  }

  // ---------------------------------------------------------- bibliography
  function addBiblioRow(b) {
    const li = document.createElement('li');
    const row = el('div', { class: 'bib-row' });
    const main = el('div', { class: 'bib-main' });
    const ctl = el('span', { class: 'ctl' });
    li.appendChild(row);
    row.appendChild(main);
    row.appendChild(ctl);
    if (b.source !== undefined && b.source !== '' || b.kind === 'source') {
      let source = b.source || '';
      const cit = el('div', { class: 'cit' });
      const meta = el('div');
      const loc = el('input', { class: 'loc', placeholder: 'pp. 12-15' });
      loc.value = b.loc || '';
      loc.oninput = () => setDirty(true);
      const draw = (html) => {
        cit.innerHTML = html || '';
        cit.className = 'cit' + (html ? '' : ' bad');
        if (!html) cit.textContent = source ? 'Fuente "' + source + '" no encontrada en fuentes.csv' : '(elija una fuente)';
      };
      draw(b.citation);
      meta.appendChild(el('span', { class: 'src-id' }, 'ID ' + (source || '—') + ' · loc: '));
      meta.appendChild(loc);
      meta.appendChild(el('button', { type: 'button', onclick: async () => {
        const p = await picker('source');
        if (p) { source = p.id; draw(p.html); meta.firstChild.textContent = 'ID ' + source + ' · loc: '; setDirty(true); }
      } }, 'cambiar fuente'));
      main.appendChild(cit);
      main.appendChild(meta);
      li._get = () => ({ source, loc: loc.value });
      if (!source) setTimeout(() => meta.querySelector('button').click(), 0);
    } else {
      const ed = el('div', { class: 'bib-text', contenteditable: 'true' });
      ed.innerHTML = b.html || '';
      wireEditable(ed);
      ed.addEventListener('input', () => setDirty(true));
      main.appendChild(ed);
      li._get = () => ({ source: '', html: ed.innerHTML });
      if (!b.html) setTimeout(() => ed.focus(), 0);
    }
    const mv = (t, title, f) => ctl.appendChild(el('button', { type: 'button', title, onclick: () => { f(); setDirty(true); } }, t));
    mv('↑', 'subir', () => { if (li.previousElementSibling) li.parentNode.insertBefore(li, li.previousElementSibling); });
    mv('↓', 'bajar', () => { if (li.nextElementSibling) li.parentNode.insertBefore(li.nextElementSibling, li); });
    mv('×', 'quitar', () => { if (confirm('¿Quitar esta entrada?')) li.remove(); });
    $('#biblio').appendChild(li);
  }

  // ---------------------------------------------------------- preview
  async function refreshPreview() {
    if (!state.current) return;
    const d = collect();
    d.lang = $('#preview-lang').value;
    const r = await api('POST', '/api/preview', d);
    $('#preview').innerHTML = r.html || '';
    const pp = $('#preview-problems');
    pp.innerHTML = '';
    (r.problems || []).forEach(([lvl, m]) => {
      const div = el('div', { class: 'msg ' + (lvl === 'error' ? 'error' : 'warn') }, m.replace(/^concept [^:]+: /, ''));
      pp.appendChild(div);
    });
    $$('#preview a').forEach(a => {
      a.target = '_blank';
      if (a.dataset.goto) a.onclick = e => { e.preventDefault(); openConcept(a.dataset.goto); };
      else if (a.getAttribute('href') && a.getAttribute('href').startsWith('/apps/')) a.href = state.site + a.getAttribute('href');
    });
  }

  // ---------------------------------------------------------- raw XML
  async function openRaw() {
    if (state.dirty && !confirm('Hay cambios sin guardar en el formulario; el XML muestra la última versión guardada. ¿Continuar?')) return;
    const r = await api('GET', '/api/raw/' + encodeURIComponent(state.origId));
    $('#raw-text').value = r.xml;
    $('#raw-messages').innerHTML = '';
    const dlg = $('#raw-dialog');
    $('#raw-cancel').onclick = () => dlg.close();
    $('#raw-save').onclick = async () => {
      const s = await api('POST', '/api/raw/' + encodeURIComponent(state.origId), { xml: $('#raw-text').value, version: r.version });
      if (!s.ok) {
        $('#raw-messages').innerHTML = '';
        (s.errors || []).forEach(m => $('#raw-messages').appendChild(el('div', { class: 'msg error' }, m)));
        return;
      }
      dlg.close();
      setDirty(false);
      state.current = null;
      await loadList();
      fill(await api('GET', '/api/concept/' + encodeURIComponent(state.origId)));
      msg('XML guardado.', 'ok');
    };
    dlg.showModal();
  }

  async function addCategory() {
    const code = (prompt('Código de la nueva categoría (2-8 minúsculas, p.ej. "jur"):') || '').trim().toLowerCase();
    if (!code) return;
    const old = state.categories.find(c => c.code === code);
    const es = prompt('Nombre en español:', old ? old.es : '');
    if (!es) return;
    const en = prompt('Name in English:', old ? old.en : '') || '';
    const r = await api('POST', '/api/category', { code, es, en, version: state.version });
    if (!r.ok) { alert((r.errors || []).join('\n')); return; }
    await loadList();
    msg('Categoría "' + code + '" guardada.', 'ok');
  }

  async function validateAll() {
    const r = await api('GET', '/api/validate');
    const list = Array.from(r).filter(x => x && x.level);
    const errs = list.filter(x => x.level === 'error');
    const warns = list.filter(x => x.level === 'warning');
    if (!$('#form').hidden) {
      msg([errs.length ? errs.length + ' error(es):' : 'tesauro.xml es válido.'].concat(errs.map(x => x.msg))
        .concat(warns.length ? ['\n' + warns.length + ' aviso(s) (enlaces antiguos sin destino):\n' + warns.map(x => x.msg).join('\n')] : []),
        errs.length ? 'error' : (warns.length ? 'warn' : 'ok'));
    } else {
      alert((errs.length ? errs.length + ' errores' : 'Válido') + ', ' + warns.length + ' avisos.' +
            (errs.length ? '\n\n' + errs.map(x => x.msg).join('\n') : ''));
    }
  }

  // ---------------------------------------------------------- wiring
  function init() {
    document.execCommand('defaultParagraphSeparator', false, 'p');
    document.execCommand('styleWithCSS', false, false);
    $('#search').addEventListener('input', renderList);
    $('#cat-filter').addEventListener('change', renderList);
    $('#btn-new').onclick = newConcept;
    $('#btn-save').onclick = save;
    $('#btn-delete').onclick = del;
    $('#btn-raw').onclick = openRaw;
    $('#btn-validate').onclick = validateAll;
    $('#btn-add-cat').onclick = addCategory;
    $('#btn-preview').onclick = () => { $('#preview-pane').hidden = !$('#preview-pane').hidden; if (!$('#preview-pane').hidden) refreshPreview(); };
    $('#btn-preview-close').onclick = () => { $('#preview-pane').hidden = true; };
    $('#btn-preview-refresh').onclick = refreshPreview;
    $('#preview-lang').onchange = refreshPreview;
    $('#btn-add-source').onclick = () => { addBiblioRow({ kind: 'source', source: '' }); setDirty(true); };
    $('#btn-add-text').onclick = () => { addBiblioRow({ html: '' }); setDirty(true); };
    $$('#section-tabs button').forEach(b => { b.onclick = () => showSection(b.dataset.sec); });
    $$('#toolbar button').forEach(b => {
      b.addEventListener('mousedown', e => { e.preventDefault(); currentRange(); });   // keep the text selection
      b.addEventListener('click', () => command(b.dataset.cmd));
    });
    $('#form').addEventListener('input', e => {
      if (e.target.closest('.rich, .bib-text')) return;
      setDirty(true);
      if (e.target.name === 'label_es') $('#title').textContent = e.target.value;
    });
    $('#form').addEventListener('change', e => { if (e.target.name === 'cat' || e.target.name === 'status') setDirty(true); });
    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
    });
    window.addEventListener('beforeunload', e => { if (state.dirty) { e.preventDefault(); e.returnValue = ''; } });
    let pvTimer = null;
    document.addEventListener('input', () => {
      if ($('#preview-pane').hidden) return;
      clearTimeout(pvTimer);
      pvTimer = setTimeout(refreshPreview, 900);
    });
    SECTIONS.forEach(editorFor);
    loadList().then(() => {
      const h = decodeURIComponent(location.hash.slice(1));
      if (h) openConcept(h);
    });
  }

  init();
})();
