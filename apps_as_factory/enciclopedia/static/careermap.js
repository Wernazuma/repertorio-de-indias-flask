// Map tab of the prosopographic pages: birth, offices (numbered) and death.
// The entries come from the list beside the map (people_detail.html).
function initCareerMap(tab, pane) {
  if (!tab || !pane) return;
  var KINDS = ['birth', 'office', 'death'];

  // "1, 2, 5–7": the office numbers of a balloon, runs of three or more joined
  function ranges(numbers) {
    var out = [];
    numbers.sort(function (a, b) { return a - b; });
    for (var i = 0; i < numbers.length; i++) {
      var first = i;
      while (numbers[i + 1] === numbers[i] + 1) i++;
      if (i - first > 1) out.push(numbers[first] + '\u2013' + numbers[i]);
      else for (var j = first; j <= i; j++) out.push(numbers[j]);
    }
    return out.join(', ');
  }

  function parts(items) {
    return KINDS.map(function (kind) {
      var own = items.filter(function (it) { return it.kind === kind; });
      return { kind: kind, text: !own.length ? '' :
        kind === 'office' ? ranges(own.map(function (it) { return +it.sign; })) : own[0].sign };
    }).filter(function (p) { return p.text; });
  }

  function icon(items) {
    var box = document.createElement('div');
    box.className = 'cv-balloon';
    parts(items).forEach(function (p) {
      var span = document.createElement('span');
      span.className = 'cv-' + p.kind;
      span.textContent = p.text;
      box.appendChild(span);
    });
    return L.divIcon({ className: '', html: box, iconSize: [0, 0], popupAnchor: [0, -32] });
  }

  function popup(items) {
    var box = document.createElement('div');
    items.forEach(function (it) {
      var row = box.appendChild(document.createElement('div'));
      row.className = 'cv-pop';
      var tag = row.appendChild(document.createElement('span'));
      tag.className = 'cv-tag cv-' + it.kind;
      tag.textContent = it.sign;
      row.appendChild(it.li.querySelector('.cv-text').cloneNode(true));
    });
    return box;
  }

  function draw() {
    var el = pane.querySelector('.cv-map');
    if (typeof L === 'undefined') { el.textContent = el.dataset.failed; return; }
    var items = Array.prototype.map.call(pane.querySelectorAll('li[data-lat]'), function (li) {
      return { li: li, kind: li.dataset.kind, sign: li.dataset.sign, at: L.latLng(+li.dataset.lat, +li.dataset.lon) };
    });
    var map = L.map(el, { scrollWheelZoom: false, zoomAnimation: false });
    map.attributionControl.setPrefix(false);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; OpenStreetMap'
    }).addTo(map);
    var layer = L.layerGroup().addTo(map), markers = [];

    // One balloon per place. Balloons that would cover each other at this zoom
    // are joined as well, and separate again when the user zooms in.
    function place() {
      var groups = items.map(function (it) { return { items: [it], at: map.project(it.at) }; });
      function width(g) {
        return parts(g.items).reduce(function (w, p) { return w + 14 + 7.5 * p.text.length; }, 4);
      }
      for (var i = 0; i < groups.length; i++) {
        for (var j = i + 1; j < groups.length; j++) {
          var a = groups[i], b = groups[j];
          if (Math.abs(a.at.x - b.at.x) >= (width(a) + width(b)) / 2 || Math.abs(a.at.y - b.at.y) >= 28) continue;
          var n = a.items.length, m = b.items.length;
          a.at = a.at.multiplyBy(n).add(b.at.multiplyBy(m)).divideBy(n + m);
          a.items = a.items.concat(b.items);
          groups.splice(j, 1);
          i = -1;                             // the joined balloon is wider: start again
          break;
        }
      }
      layer.clearLayers();
      markers = groups.map(function (g) {
        g.items.sort(function (a, b) { return items.indexOf(a) - items.indexOf(b); });
        g.marker = L.marker(map.unproject(g.at), {
          icon: icon(g.items), riseOnHover: true,
          title: parts(g.items).map(function (p) { return p.text; }).join(' ')
        }).bindPopup(popup(g.items), { maxHeight: 220, maxWidth: 260 }).addTo(layer);
        return g;
      });
    }

    var bounds = L.latLngBounds(items.map(function (it) { return it.at; }));
    map.fitBounds(bounds, { paddingTopLeft: [40, 50], paddingBottomRight: [40, 20], maxZoom: 6, animate: false });
    place();
    map.on('zoomend', place);
    if (window.ResizeObserver) new ResizeObserver(function () { map.invalidateSize(); }).observe(el);

    // The signs in the list open their balloon
    items.forEach(function (it) {
      it.li.querySelector('button').addEventListener('click', function () {
        map.setView(it.at, Math.max(map.getZoom(), 6), { animate: false });
        markers.forEach(function (g) { if (g.items.indexOf(it) >= 0) g.marker.openPopup(); });
        if (window.matchMedia('(max-width: 700px)').matches) el.scrollIntoView({ block: 'nearest' });
      });
    });
  }

  // The map needs the size of the visible tab: draw it when first opened
  tab.addEventListener('click', draw, { once: true });
}
