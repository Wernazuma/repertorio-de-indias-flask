/* "Create map" tab of the territory pages: relief, the territory's shape, and
   the layers the user switches on. Data: mapmaker.py. Texts and addresses come
   from the page (territory_detail.html), which calls initMapMaker(box, levels, cfg). */
(function () {
  'use strict';

  var RELIEF = 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Terrain_Base/MapServer/tile/{z}/{y}/{x}';
  var SHAPE = '#9a3b26', WATER = '#3b86c4', DIOCESE = '#c2188f',
      PEOPLE = '#e0701b', PEOPLE_SIZE = 5,
      FOG_SIZE = 512, FOG_BLUR = 5;

  // Symbols: one coloured dot per kind of place, most specific first. Parishes and
  // head missions carry a cross, also when the dot is that of a town, fort or mine.
  // The last one takes every place, so it also shows those that the importance
  // chosen for the other rows leaves out.
  // `group` is the row of switches the kind belongs to.
  var KINDS = [
    { letter: 'c', group: 'towns', color: '#b3261e' },
    { letter: 'n', group: 'mines', color: '#c98a00' },
    { letter: 'f', group: 'forts', color: '#222222' },
    { letter: 'p', group: 'parishes', color: '#4a3aa7', cross: true },
    { letter: 'm', group: 'missions', color: '#1b7f4b', cross: true },
    { letter: '', group: 'others', color: '#7a7a7a' }
  ];

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  // Fog for the frontiers: a square of irregular white and grey patches that can be
  // repeated without seams. Always the same, so that map and image agree.
  var fogTile = null;
  function fog() {
    if (fogTile) return fogTile;
    var n = FOG_SIZE, sum = new Float32Array(n * n), seed = 7, low = Infinity, high = -Infinity;
    function random() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
    [[4, 1], [8, 0.6], [16, 0.35], [32, 0.18], [64, 0.1]].forEach(function (octave) {
      var cells = octave[0], step = n / cells, grid = [], i;
      for (i = 0; i < cells * cells; i++) grid.push(random());
      for (i = 0; i < n * n; i++) {
        var u = (i % n) / step, v = Math.floor(i / n) / step, a = Math.floor(u), b = Math.floor(v),
            du = u - a, dv = v - b, a2 = (a + 1) % cells, b2 = (b + 1) % cells;
        du = du * du * (3 - 2 * du); dv = dv * dv * (3 - 2 * dv);
        sum[i] += octave[1] * ((grid[b * cells + a] * (1 - du) + grid[b * cells + a2] * du) * (1 - dv) +
                               (grid[b2 * cells + a] * (1 - du) + grid[b2 * cells + a2] * du) * dv);
      }
    });
    sum.forEach(function (v) { low = Math.min(low, v); high = Math.max(high, v); });
    fogTile = document.createElement('canvas');
    fogTile.width = fogTile.height = n;
    var g = fogTile.getContext('2d'), image = g.createImageData(n, n);
    sum.forEach(function (v, i) {
      var t = Math.min(1, Math.max(0, ((v - low) / (high - low) - 0.25) * 2));      // 0 grey, 1 white
      image.data[4 * i] = 172 + 83 * t;
      image.data[4 * i + 1] = 181 + 74 * t;
      image.data[4 * i + 2] = 190 + 65 * t;
      image.data[4 * i + 3] = 200 + 35 * t;
    });
    g.putImageData(image, 0, 0);
    return fogTile;
  }

  // How far the cross stands out above the dot
  function crossHeight(r) { return 3.5 + r * 0.4; }

  // One symbol on a canvas: used for the map, the image and its legend.
  // s: { shape: 'dot' | 'cross' (dot with a cross on top) | 'triangle', color }
  function drawSymbol(g, x, y, r, s) {
    g.save();
    g.lineCap = 'butt';
    g.lineJoin = 'miter';
    if (s.shape === 'cross') {
      // The foot of the cross lies under the dot; first the white edge of both, then the colour
      var h = crossHeight(r), top = y - r - h, arm = h * 0.42, bar = top + h * 0.42;
      [['#fff', 3.2, 0.8, 0.5], [s.color, 1.4, 0, -0.5]].forEach(function (pass) {
        g.beginPath();
        g.moveTo(x, y); g.lineTo(x, top - pass[2]);
        g.moveTo(x - arm - pass[2], bar); g.lineTo(x + arm + pass[2], bar);
        g.strokeStyle = pass[0]; g.lineWidth = pass[1]; g.stroke();
        g.beginPath();
        g.arc(x, y, r + pass[3], 0, 2 * Math.PI);
        g.fillStyle = pass[0]; g.fill();
      });
      g.restore();
      return;
    }
    g.beginPath();
    if (s.shape === 'triangle') {
      g.moveTo(x, y - r * 1.15); g.lineTo(x + r, y + r * 0.75); g.lineTo(x - r, y + r * 0.75);
      g.closePath();
    } else g.arc(x, y, r, 0, 2 * Math.PI);
    g.fillStyle = s.color; g.fill();
    g.strokeStyle = '#fff'; g.lineWidth = 1; g.stroke();
    g.restore();
  }

  // Leaflet marker with such a symbol (options: radius, symbol)
  var SymbolMarker = window.L && L.CircleMarker.extend({
    _updateBounds: function () {
      L.CircleMarker.prototype._updateBounds.call(this);
      if (this.options.symbol.shape === 'cross') {
        this._pxBounds.extend(this._point.subtract([0, this._radius + crossHeight(this._radius) + 3]));
      }
    },
    _updatePath: function () {
      var canvas = this._renderer;
      if (!canvas._drawing || this._empty()) return;
      drawSymbol(canvas._ctx, this._point.x, this._point.y, this._radius, this.options.symbol);
    }
  });

  window.initMapMaker = function (box, levels, cfg) {
    var form = box.querySelector('form'), note = box.querySelector('.mm-note'),
        level = form.elements.level, year = form.elements.year,
        save = box.querySelector('.mm-save'), wide = box.querySelector('.mm-wide'), written = [], drawn = null, fitted = '', status = '',
        map = null, layers = {}, labels = null, bounds = null, data = {}, version = 0, timer;

    levels.forEach(function (l) { level.add(new Option(l.label, l.value)); });

    // --- Level and year -----------------------------------------------------
    function spans() { return levels[level.selectedIndex].years; }
    function available() {
      var y = Number(year.value);
      return year.value !== '' && spans().some(function (s) { return y >= s[0] && y <= s[1]; });
    }
    function syncYear() {
      var s = spans();
      year.title = s.map(function (p) { return p[0] === p[1] ? p[0] : p[0] + '\u2013' + p[1]; }).join(', ');
      year.placeholder = s[0][0] + '\u2013' + s[s.length - 1][1];
      if (!available()) year.value = s[s.length - 1][1];
    }

    // --- Data: each part is fetched once per level and year, when first needed
    function load(part) {
      if (data[part]) return;
      var mine = version;
      data[part] = { state: 'loading' };
      fetch(cfg.url.replace('PART', part) + '?level=' + encodeURIComponent(level.value) +
            '&year=' + encodeURIComponent(year.value))
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { d.state = 'ok'; return d; }, function () { return { state: 'failed' }; })
        .then(function (d) {
          if (mine !== version) return;            // level or year changed meanwhile
          data[part] = d;
          if (part === 'base' && d.state === 'ok') {
            bounds = shapeBounds(d.shape);
            fit();
          }
          draw();
        });
    }
    function restart() {
      version++;
      data = {};
      draw();
    }
    function ready(part) { return data[part] && data[part].state === 'ok'; }

    // --- Switches -----------------------------------------------------------
    function on(name) { return form.elements[name].checked; }
    function syncRows() {
      box.querySelectorAll('.mm-row').forEach(function (row) {
        var show = row.querySelector('.mm-show').checked;
        row.querySelectorAll('.mm-label, select').forEach(function (c) { c.disabled = !show; });
      });
    }

    // --- Drawing ------------------------------------------------------------
    function shapeBounds(geometries) {
      return L.geoJSON(geometries).getBounds();
    }
    function fit() {
      map.invalidateSize();
      if (bounds) map.fitBounds(bounds, { padding: [15, 15], animate: false });
      fitted = view();
    }
    function view() { return map.getCenter() + '|' + map.getZoom(); }
    // Hides the panel with the switches and enlarges the map, or shows it again
    function toggleWide() {
      var untouched = view() === fitted, on = box.classList.toggle('mm-enlarged');
      wide.textContent = on ? cfg.texts.showPanel : cfg.texts.hidePanel;
      wide.setAttribute('aria-expanded', String(!on));
      if (untouched) fit(); else map.invalidateSize();     // keeps a view the user has chosen
      box.querySelector('.mm-side').scrollIntoView({ block: 'nearest' });
    }
    function feature(f) { return { type: 'Feature', properties: { name: f.name }, geometry: f.geometry }; }
    function pane(name, z) {
      map.createPane(name).style.zIndex = z;
      if (name !== 'mm-places') map.getPane(name).style.pointerEvents = 'none';
    }
    function pageLink(text, href) {
      var link = el('a', '', text);
      link.href = href;
      link.target = '_blank';
      link.rel = 'noopener';
      return link;
    }
    function peoplePopup(f) {
      var out = el('div');
      out.appendChild(f.page ? pageLink(f.name, cfg.people.replace('PEOPLE', encodeURIComponent(f.page)))
        : el('b', '', f.name));
      if (f.group && f.group !== f.name) out.appendChild(el('div', '', f.group));
      return out;
    }
    function popup(p) {
      var out = el('div');
      out.appendChild(pageLink(p[1], cfg.place.replace('PLACE', encodeURIComponent(p[0]))));
      out.appendChild(el('div', '', p[7] + (p[8] ? ' \u00b7 ' + p[8] : '')));
      out.appendChild(el('div', '', cfg.texts.importance + ': ' + p[5]));
      return out;
    }

    // The kind a place is drawn as, or null: the first kind whose group is on
    function visible(p) {
      var hit = null, label = false, cross = false;
      if (on('inside') && !p[6]) return null;
      KINDS.forEach(function (k) {
        if (p[4].indexOf(k.letter) < 0 || !on(k.group)) return;
        var min = form.elements[k.group + '_min'].value;
        if (min !== '' && p[5] < Number(min)) return;
        hit = hit || k;
        cross = cross || !!k.cross;
        label = label || on(k.group + '_label');
      });
      return hit && { place: p, label: label, symbol: { shape: cross ? 'cross' : 'dot', color: hit.color } };
    }

    // Grows with the importance up to 5, then hardly: 6 is a little larger, 7 to 9 are one size
    function radius(p) { return p[5] >= 7 ? 5.2 : p[5] === 6 ? 4.9 : Math.max(2.5, 1.5 + p[5] * 0.6); }

    var shown = [];
    function draw() {
      if (!map) return;
      syncRows();
      Object.keys(layers).forEach(function (k) { map.removeLayer(layers[k]); });
      layers = {};
      shown = [];
      save.disabled = true;
      if (!available()) {
        note.textContent = cfg.texts.years + ' ' + year.title;
        drawLabels();
        return;
      }
      // What the map shows; the fields may already hold a newer choice
      drawn = { level: level.value, text: level.options[level.selectedIndex].text, year: year.value };
      load('base');
      if (on('water')) load('agua');
      if (on('dioceses')) load('obispados');
      if (on('frontiers')) load('fronteras');
      if (on('peoples')) load('pueblos');

      if (ready('base')) {
        layers.shape = L.geoJSON(data.base.shape, { pane: 'mm-shape', interactive: false,
          style: { color: SHAPE, weight: 2.5, fillOpacity: 0.08 } }).addTo(map);
        shown = data.base.places.map(visible).filter(Boolean)
          .sort(function (a, b) { return a.place[5] - b.place[5]; });      // important ones on top
        layers.places = L.layerGroup(shown.map(function (s) {
          var p = s.place;
          return new SymbolMarker([p[2], p[3]], { pane: 'mm-places', renderer: map.mmCanvas,
            radius: radius(p), weight: 1, symbol: s.symbol }).bindPopup(function () { return popup(p); });
        })).addTo(map);
      }
      if (on('water') && ready('agua')) {
        layers.lakes = L.geoJSON(data.agua.lakes.map(feature), { pane: 'mm-water', interactive: false,
          style: { color: WATER, weight: 1, fillColor: '#a9d0ec', fillOpacity: 0.9 } }).addTo(map);
        layers.rivers = L.geoJSON(data.agua.rivers.map(feature), { pane: 'mm-water', interactive: false,
          style: { color: WATER, weight: 1.6 } }).addTo(map);
      }
      if (on('dioceses') && ready('obispados')) {
        layers.dioceses = L.geoJSON(data.obispados.dioceses.map(feature), { pane: 'mm-dioceses',
          interactive: false, style: { color: DIOCESE, weight: 1.8, fill: false } }).addTo(map);
      }
      if (on('frontiers') && ready('fronteras')) {
        layers.frontiers = L.geoJSON(data.fronteras.frontiers.map(feature), { pane: 'mm-frontiers',
          interactive: false, style: { stroke: false, fillColor: 'url(#mm-fog)', fillOpacity: 1 } }).addTo(map);
      }
      if (on('peoples') && ready('pueblos')) {
        layers.peoples = L.layerGroup(data.pueblos.peoples.map(function (f) {
          var c = f.geometry.coordinates;
          return new SymbolMarker([c[1], c[0]], { pane: 'mm-places', renderer: map.mmCanvas,
            radius: PEOPLE_SIZE, weight: 1, symbol: { shape: 'triangle', color: PEOPLE }
          }).bindPopup(function () { return peoplePopup(f); });
        })).addTo(map);
      }
      var states = Object.keys(data).map(function (k) { return data[k].state; });
      save.disabled = !layers.shape || states.indexOf('loading') >= 0;
      status = note.textContent = states.indexOf('failed') >= 0 ? cfg.texts.failed
        : states.indexOf('loading') >= 0 ? cfg.texts.loading
        : cfg.texts.count.replace('{n}', shown.length);
      drawLabels();
    }

    // --- Labels: only those that fit, the most important first --------------
    function rings(g) {
      return g.type === 'Polygon' ? g.coordinates
        : g.type === 'MultiPolygon' ? [].concat.apply([], g.coordinates)
        : g.type === 'LineString' ? [g.coordinates] : g.coordinates;
    }
    function toPixels(g) {
      return rings(g).map(function (r) {
        return r.map(function (c) { return map.latLngToContainerPoint([c[1], c[0]]); });
      });
    }
    // Middle of the longest stretch of a river inside the map window
    function onLine(g, size) {
      var best = [];
      toPixels(g).forEach(function (line) {
        var run = [];
        line.forEach(function (p) {
          if (p.x > 0 && p.y > 0 && p.x < size.x && p.y < size.y) {
            run.push(p);
            if (run.length > best.length) best = run;
          } else run = [];
        });
      });
      return best.length > 2 ? best[best.length >> 1] : null;
    }
    // Middle of the widest place of an area inside the map window
    function inArea(g, size) {
      var lines = toPixels(g), best = null, width = 0;
      for (var i = 1; i < 12; i++) {
        var y = size.y * i / 12 + 0.01, xs = [];
        lines.forEach(function (r) {
          for (var j = 1; j < r.length; j++) {
            var a = r[j - 1], b = r[j];
            if ((a.y > y) !== (b.y > y)) xs.push(a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y));
          }
        });
        xs.sort(function (a, b) { return a - b; });
        for (var k = 1; k < xs.length; k += 2) {
          var from = Math.max(0, xs[k - 1]), to = Math.min(size.x, xs[k]);
          if (to - from > width) { width = to - from; best = L.point((from + to) / 2, y); }
        }
      }
      return width > 30 ? best : null;
    }
    var pen = document.createElement('canvas').getContext('2d');
    function drawLabels() {
      labels.clearLayers();
      written = [];
      var size = map.getSize(), taken = [];
      // Tries the given positions around the point; a label that fits nowhere is left out
      function put(text, at, cls, px, spots) {
        pen.font = px + 'px sans-serif';
        var w = pen.measureText(text).width + 6, h = px + 4;
        for (var i = 0; i < spots.length; i++) {
          var x = at.x + (spots[i][0] > 0 ? spots[i][0] : spots[i][0] < 0 ? spots[i][0] - w : -w / 2),
              y = at.y + spots[i][1] - h / 2;
          if (x < 0 || y < 0 || x + w > size.x || y + h > size.y) continue;
          if (taken.some(function (t) { return x < t[2] && x + w > t[0] && y < t[3] && y + h > t[1]; })) continue;
          taken.push([x, y, x + w, y + h]);
          written.push({ text: text, x: x + 3, y: y + h / 2, cls: cls, px: px });
          var span = el('span', '', text);
          L.marker(map.containerPointToLatLng([x, y]), { pane: 'mm-labels', interactive: false, keyboard: false,
            icon: L.divIcon({ className: 'mm-text ' + cls, html: span, iconSize: null, iconAnchor: [0, 0] })
          }).addTo(labels);
          return true;
        }
        return false;
      }
      if (layers.dioceses && on('dioceses_label')) {
        data.obispados.dioceses.forEach(function (d) {
          var at = d.name && inArea(d.geometry, size);
          if (at) put(d.name, at, 'mm-text-diocese', 13, [[0, 0], [0, 22], [0, -22], [0, 44], [0, -44]]);
        });
      }
      if (layers.frontiers && on('frontiers_label')) {
        data.fronteras.frontiers.forEach(function (f) {
          var at = f.name && inArea(f.geometry, size);
          if (at) put(f.name, at, 'mm-text-frontier', 13, [[0, 0], [0, 22], [0, -22], [0, 44], [0, -44]]);
        });
      }
      // Labels must not cover the dots of important places
      shown.forEach(function (s) {
        if (s.place[5] < 6) return;
        var c = map.latLngToContainerPoint([s.place[2], s.place[3]]);
        taken.push([c.x - 4, c.y - 4, c.x + 4, c.y + 4]);
      });
      for (var i = shown.length - 1; i >= 0; i--) {
        if (!shown[i].label) continue;
        var p = shown[i].place, pt = map.latLngToContainerPoint([p[2], p[3]]);
        if (pt.x < 0 || pt.y < 0 || pt.x > size.x || pt.y > size.y) continue;
        var over = shown[i].symbol.shape === 'cross' ? -radius(p) - crossHeight(radius(p)) - 8 : -14;
        put(p[1], pt, p[5] >= 6 ? 'mm-text-big' : '', p[5] >= 6 ? 13 : 11, [[7, 0], [-7, 0], [0, over], [0, 14],
          [5, -11], [5, 11], [-5, -11], [-5, 11]]);
      }
      if (layers.peoples && on('peoples_label')) {
        data.pueblos.peoples.forEach(function (f) {
          var pt = map.latLngToContainerPoint([f.geometry.coordinates[1], f.geometry.coordinates[0]]);
          if (!f.name || pt.x < 0 || pt.y < 0 || pt.x > size.x || pt.y > size.y) return;
          put(f.name, pt, 'mm-text-people', 11, [[7, 0], [-7, 0], [0, -14], [0, 14]]);
        });
      }
      if (layers.rivers && on('water_label')) {
        var done = {};
        data.agua.rivers.concat(data.agua.lakes).forEach(function (f, n) {
          if (!f.name || done[f.name]) return;
          var at = n < data.agua.rivers.length ? onLine(f.geometry, size) : inLake(f.geometry);
          if (at && put(f.name, at, 'mm-text-water', 11, [[6, 0], [-6, 0], [0, -12], [0, 12]])) done[f.name] = 1;
        });
      }
    }
    function inLake(g) { return map.latLngToContainerPoint(L.geoJSON(g).getBounds().getCenter()); }

    // --- Image: the map as shown, drawn anew at double size, with legend -----
    function loadTile(z, x, y) {
      return new Promise(function (done, failed) {
        var img = new Image();
        img.crossOrigin = 'anonymous';            // else the canvas could not be saved
        img.onload = function () { done(img); };
        img.onerror = failed;
        img.src = RELIEF.replace('{z}', z).replace('{y}', y).replace('{x}', x);
      });
    }
    // Relief tiles for the map window, one zoom level finer where there is one
    function tiles(size) {
      var zoom = map.getZoom(), z = Math.min(cfg.reliefZoom, Math.ceil(zoom) + 1), n = Math.pow(2, z),
          side = 256 * Math.pow(2, zoom - z),
          corner = map.project(map.containerPointToLatLng([0, 0]), zoom), jobs = [];
      for (var y = Math.floor(corner.y / side); y * side < corner.y + size.y; y++) {
        for (var x = Math.floor(corner.x / side); x * side < corner.x + size.x; x++) {
          if (y < 0 || y >= n) continue;
          jobs.push(function (x, y) {
            return loadTile(z, ((x % n) + n) % n, y).then(function (img) {
              return { img: img, x: x * side - corner.x, y: y * side - corner.y, side: side };
            });
          }(x, y));
        }
      }
      return Promise.all(jobs);
    }
    function legend() {
      var rows = [];
      box.querySelectorAll('.mm-row').forEach(function (row) {
        var show = row.querySelector('.mm-show'), min = row.querySelector('select'),
            key = row.querySelector('.mm-key').dataset,
            layer = { water: 'rivers', dioceses: 'dioceses', frontiers: 'frontiers', peoples: 'peoples' }[show.name];
        if (!show.checked || (layer && !layers[layer])) return;
        rows.push({ shape: key.shape, color: key.color, path: key.path, text: row.querySelector('.mm-name').textContent.trim() +
                      (min && min.value ? ' (' + cfg.texts.importance.toLowerCase() + ' \u2265 ' + min.value + ')' : '') });
      });
      return rows;
    }
    // Draws everything on a canvas; the map must not change until this returns
    function paint(size, relief, scale) {
      var SCALE = 2, MARGIN = 14, HEAD = 40, ROW = 19, width = size.x + 2 * MARGIN,
          c = document.createElement('canvas'), g = c.getContext('2d'), rows = legend(), places = [], x, y;
      // Legend: as many entries in a line as fit
      g.font = '13px sans-serif';
      x = MARGIN; y = 0;
      rows.forEach(function (r) {
        var w = 21 + g.measureText(r.text).width + 20;
        if (x > MARGIN && x + w > width - MARGIN) { x = MARGIN; y += ROW; }
        places.push([x, y]);
        x += w;
      });
      var credits = [cfg.texts.relief + ': Esri, USGS, NOAA | HGIS de las Indias, Werner Stangl (ed.)',
                     location.origin + location.pathname],
          foot = HEAD + size.y + 14 + (rows.length ? y + ROW : 0),
          height = foot + credits.length * 15 + 10;
      c.width = width * SCALE;
      c.height = height * SCALE;
      g.scale(SCALE, SCALE);
      g.fillStyle = '#fff';
      g.fillRect(0, 0, width, height);
      g.textBaseline = 'middle';
      g.lineJoin = 'round';
      g.fillStyle = '#222';
      g.font = 'bold 18px serif';
      g.fillText(cfg.name + ' \u2013 ' + drawn.text + ', ' + drawn.year,
                 MARGIN, HEAD / 2 + 2, size.x);

      g.save();
      g.translate(MARGIN, HEAD);
      g.beginPath(); g.rect(0, 0, size.x, size.y); g.clip();
      // Slightly enlarged, so that no seams show between the tiles
      relief.forEach(function (t) { g.drawImage(t.img, t.x, t.y, t.side + 0.5, t.side + 0.5); });
      function trace(geometry, closed) {
        g.beginPath();
        toPixels(geometry).forEach(function (line) {
          line.forEach(function (p, i) { if (i) g.lineTo(p.x, p.y); else g.moveTo(p.x, p.y); });
          if (closed) g.closePath();
        });
      }
      function draw(geometry, closed, color, weight, fill) {
        trace(geometry, closed);
        if (fill) { g.fillStyle = fill; g.fill('evenodd'); }
        g.strokeStyle = color; g.lineWidth = weight; g.stroke();
      }
      if (layers.frontiers) {
        // Drawn apart, a little larger than the map, and laid over it with soft edges
        var f = document.createElement('canvas'), h = f.getContext('2d'), edge = 4 * FOG_BLUR,
            origin = map.layerPointToContainerPoint([0, 0]);      // where the pattern starts on the map
        f.width = (size.x + 2 * edge) * SCALE;
        f.height = (size.y + 2 * edge) * SCALE;
        h.scale(SCALE, SCALE);
        h.translate(edge + origin.x, edge + origin.y);
        h.fillStyle = h.createPattern(fog(), 'repeat');
        data.fronteras.frontiers.forEach(function (area) {
          h.beginPath();
          toPixels(area.geometry).forEach(function (line) {
            line.forEach(function (p, i) {
              if (i) h.lineTo(p.x - origin.x, p.y - origin.y); else h.moveTo(p.x - origin.x, p.y - origin.y);
            });
            h.closePath();
          });
          h.fill('evenodd');
        });
        g.save();
        g.filter = 'blur(' + FOG_BLUR * SCALE + 'px)';
        g.drawImage(f, -edge, -edge, size.x + 2 * edge, size.y + 2 * edge);
        g.restore();
      }
      data.base.shape.forEach(function (s) { draw(s, true, SHAPE, 2.5, 'rgba(154,59,38,.08)'); });
      if (layers.rivers) {
        data.agua.lakes.forEach(function (f) { draw(f.geometry, true, WATER, 1, 'rgba(169,208,236,.9)'); });
        data.agua.rivers.forEach(function (f) { draw(f.geometry, false, WATER, 1.6); });
      }
      if (layers.dioceses) data.obispados.dioceses.forEach(function (f) { draw(f.geometry, true, DIOCESE, 1.8); });
      shown.forEach(function (s) {
        var p = map.latLngToContainerPoint([s.place[2], s.place[3]]);
        drawSymbol(g, p.x, p.y, radius(s.place), s.symbol);
      });
      if (layers.peoples) data.pueblos.peoples.forEach(function (f) {
        var p = map.latLngToContainerPoint([f.geometry.coordinates[1], f.geometry.coordinates[0]]);
        drawSymbol(g, p.x, p.y, PEOPLE_SIZE, { shape: 'triangle', color: PEOPLE });
      });
      written.forEach(function (w) {
        var ink = { 'mm-text-water': '#1f5f94', 'mm-text-people': '#a04a08', 'mm-text-frontier': '#4d5a64' }[w.cls];
        g.font = (ink ? 'italic ' : '') + w.px + 'px sans-serif';
        g.strokeStyle = 'rgba(255,255,255,.85)'; g.lineWidth = 3;
        g.strokeText(w.text, w.x, w.y);
        g.fillStyle = ink || (w.cls === 'mm-text-diocese' ? '#9c1173' : '#222');
        g.fillText(w.text, w.x, w.y);
      });
      if (scale) {
        g.fillStyle = 'rgba(255,255,255,.8)';
        g.fillRect(6, size.y - 26, scale.width + 8, 21);
        g.strokeStyle = '#444'; g.lineWidth = 1.5;
        g.beginPath();
        g.moveTo(10, size.y - 16); g.lineTo(10, size.y - 9);
        g.lineTo(10 + scale.width, size.y - 9); g.lineTo(10 + scale.width, size.y - 16);
        g.stroke();
        g.fillStyle = '#222'; g.font = '11px sans-serif';
        g.fillText(scale.text, 14, size.y - 18);
      }
      g.restore();
      g.strokeStyle = '#888'; g.lineWidth = 1;
      g.strokeRect(MARGIN, HEAD, size.x, size.y);

      rows.forEach(function (r, i) {
        var x = places[i][0], y = HEAD + size.y + 20 + places[i][1];
        if (r.shape === 'line') {
          g.beginPath(); g.moveTo(x, y); g.lineTo(x + 13, y);
          g.strokeStyle = r.color; g.lineWidth = 2.5; g.stroke();
        } else if (r.shape === 'fog') {
          g.save();
          g.translate(x - 1, y - 11);
          var cloud = new Path2D(r.path);
          g.fillStyle = '#d3d9de'; g.fill(cloud);
          g.strokeStyle = r.color; g.lineWidth = 1; g.stroke(cloud);
          g.restore();
        } else drawSymbol(g, x + 6, r.shape === 'cross' ? y + 3 : y, r.shape === 'cross' ? 4 : 5, r);
        x += 15;
        g.fillStyle = '#222'; g.font = '13px sans-serif';
        g.fillText(r.text, x + 4, y);
      });
      g.fillStyle = '#666'; g.font = '10.5px sans-serif';
      credits.forEach(function (text, i) { g.fillText(text, MARGIN, foot + 8 + i * 15, size.x); });
      return c;
    }
    function saveImage() {
      var size = map.getSize(), view = map.getCenter() + '|' + map.getZoom() + '|' + size,
          bar = box.querySelector('.leaflet-control-scale-line');
      save.disabled = true;
      note.textContent = cfg.texts.saving;
      tiles(size).then(function (relief) {
        // Moved or changed while the relief was loading: the user can press again
        if (view !== map.getCenter() + '|' + map.getZoom() + '|' + map.getSize() || !layers.shape) throw new Error('changed');
        var canvas = paint(size, relief, bar && { width: bar.offsetWidth, text: bar.textContent });
        return new Promise(function (done, failed) {
          canvas.toBlob(function (blob) { if (blob) done(blob); else failed(new Error('empty')); }, 'image/png');
        });
      }).then(function (blob) {
        var a = el('a'), url = URL.createObjectURL(blob);
        a.href = url;
        a.download = [cfg.file, drawn.level, drawn.year].join('_') + '.png';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
        if (note.textContent === cfg.texts.saving) note.textContent = status;
      }).catch(function () {
        note.textContent = cfg.texts.saveFailed;
      }).then(function () { save.disabled = !layers.shape; });
    }

    // --- Start: when the tab is opened for the first time -------------------
    function start() {
      var canvas = box.querySelector('.mm-map');
      map = L.map(canvas, { minZoom: 3, maxZoom: 13, zoomSnap: 0.5 }).setView([0, -75], 3);
      map.attributionControl.setPrefix(false);
      L.tileLayer(RELIEF, { maxNativeZoom: cfg.reliefZoom, maxZoom: 13,
        attribution: cfg.texts.relief + ': Esri, USGS, NOAA | HGIS de las Indias' }).addTo(map);
      L.control.scale({ imperial: false }).addTo(map);
      [['mm-frontiers', 405], ['mm-shape', 410], ['mm-water', 420], ['mm-dioceses', 430], ['mm-places', 440], ['mm-labels', 450]]
        .forEach(function (p) { pane(p[0], p[1]); });
      // Fog of the frontiers, used as their fill; the blur gives it soft edges
      canvas.insertAdjacentHTML('beforebegin', '<svg class="mm-defs" aria-hidden="true"><pattern id="mm-fog" ' +
        'patternUnits="userSpaceOnUse" width="' + FOG_SIZE + '" height="' + FOG_SIZE + '"><image width="' + FOG_SIZE +
        '" height="' + FOG_SIZE + '" href="' + fog().toDataURL() + '"/></pattern></svg>');
      map.getPane('mm-frontiers').style.filter = 'blur(' + FOG_BLUR + 'px)';
      map.mmCanvas = L.canvas({ pane: 'mm-places', tolerance: 3 });
      labels = L.layerGroup().addTo(map);
      map.on('moveend resize', drawLabels);
      syncYear();
      draw();
    }
    form.addEventListener('submit', function (e) { e.preventDefault(); });
    level.addEventListener('change', function () { syncYear(); restart(); });
    year.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(restart, 500); });
    form.addEventListener('change', function (e) { if (e.target !== level && e.target !== year) draw(); });
    box.querySelector('.mm-fit').addEventListener('click', fit);
    wide.addEventListener('click', toggleWide);
    save.addEventListener('click', saveImage);
    return function () { if (!map) start(); };
  };
})();
