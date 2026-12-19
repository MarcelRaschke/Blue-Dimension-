/* Blue Dimension Archiv: Filter (Jahr, Format, Suche) + Audio-Player.
 * Datengrundlage: window.BLUE_DIMENSION_ARCHIVE (assets/js/archive-data.js). */
(function () {
    'use strict';

    var data = window.BLUE_DIMENSION_ARCHIVE || [];

    function el(id) { return document.getElementById(id); }

    function uniqueSorted(values) {
        var seen = {}, out = [];
        values.forEach(function (v) { if (v !== null && !seen[v]) { seen[v] = true; out.push(v); } });
        return out.sort();
    }

    function buildFilters() {
        var years = uniqueSorted(data.map(function (e) { return e.year; }));
        var formats = uniqueSorted(data.map(function (e) { return e.format; }));
        var ySel = el('filter-year'), fSel = el('filter-format');
        years.forEach(function (y) {
            var o = document.createElement('option');
            o.value = String(y); o.textContent = String(y);
            ySel.appendChild(o);
        });
        formats.forEach(function (f) {
            var o = document.createElement('option');
            o.value = f; o.textContent = f;
            fSel.appendChild(o);
        });
    }

    function applyFilters() {
        var year = el('filter-year').value;
        var format = el('filter-format').value;
        var q = el('filter-search').value.trim().toLowerCase();
        var count = 0;
        data.forEach(function (e, i) {
            var row = document.getElementById('arch-row-' + e.id);
            if (!row) return;
            var match =
                (year === 'all' || String(e.year) === year) &&
                (format === 'all' || e.format === format) &&
                (q === '' || (e.style + ' ' + (e.date || '') + ' ' + e.format).toLowerCase().indexOf(q) !== -1);
            row.hidden = !match;
            if (match) count++;
        });
        el('arch-count').textContent = count + ' / ' + data.length;
    }

    function fmtUrlForPlayer(url) {
        // SoundCloud-Track-URLs ins Widget-Embed-Format übersetzen.
        var m = url.match(/^https?:\/\/soundcloud\.com\/([^\/]+)\/([^\/?#]+)/);
        if (m) {
            return 'https://w.soundcloud.com/player/?url=' +
                encodeURIComponent('https://soundcloud.com/' + m[1] + '/' + m[2]) +
                '&color=%23ff2e9a&auto_play=false&hide_related=true&show_comments=false';
        }
        return null;
    }

    window.__archivPlay = function (id) {
        var e = null;
        data.forEach(function (x) { if (x.id === id) e = x; });
        var stage = el('player-stage');
        var holder = el('player-holder');
        var title = el('player-title');
        var note = el('player-note');
        if (!e) return;
        title.textContent = e.style + (e.date ? ' · ' + e.date : '');
        holder.innerHTML = '';
        var embed = fmtUrlForPlayer(e.url);
        if (embed) {
            var iframe = document.createElement('iframe');
            iframe.width = '100%'; iframe.height = '166';
            iframe.frameBorder = 'none'; iframe.loading = 'lazy';
            iframe.allow = 'autoplay';
            iframe.src = embed;
            holder.appendChild(iframe);
            note.textContent = 'SoundCloud-Player';
            note.hidden = false;
        } else {
            var audio = document.createElement('audio');
            audio.controls = true; audio.preload = 'none'; audio.style.width = '100%';
            audio.src = e.url;
            holder.appendChild(audio);
            note.textContent = 'Historischer Radio-LoRa-Archiv-Link (RealMedia). ' +
                'Falls der Stream nicht mehr antwortet, ist die Sendung im Original-Archiv von Radio LoRa zu finden.';
            note.hidden = false;
            audio.addEventListener('error', function () {
                note.textContent = 'Dieser Archiv-Stream ist offline (RealMedia, ca. 2003\u20132010). ' +
                    'Aktuelle Sendungen: SoundCloud \u2192 siehe Musik-Seite.';
            });
            try { audio.load(); } catch (err) { /* ignore */ }
        }
        stage.hidden = false;
        stage.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    };

    window.__archivReset = function () {
        el('filter-year').value = 'all';
        el('filter-format').value = 'all';
        el('filter-search').value = '';
        applyFilters();
    };

    function render() {
        var list = el('arch-list');
        if (!list) return;
        data.forEach(function (e) {
            var row = document.createElement('article');
            row.className = 'arch-row';
            row.id = 'arch-row-' + e.id;
            var head = document.createElement('h3');
            head.textContent = e.style;
            var meta = document.createElement('p');
            meta.className = 'arch-meta';
            meta.textContent =
                (e.date || 'Datum unbekannt') + ' · ' + e.format +
                (e.year ? ' · ' + e.year : '');
            var act = document.createElement('p');
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn';
            btn.textContent = e.playable ? '▶ Anhören' : '▶ Archiv-Stream öffnen';
            btn.addEventListener('click', function () { window.__archivPlay(e.id); });
            act.appendChild(btn);
            var link = document.createElement('a');
            link.href = e.url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.className = 'arch-orig';
            link.textContent = 'Original-Link';
            act.appendChild(document.createTextNode(' '));
            act.appendChild(link);
            row.appendChild(head); row.appendChild(meta); row.appendChild(act);
            list.appendChild(row);
        });
        buildFilters();
        ['filter-year', 'filter-format'].forEach(function (id) {
            el(id).addEventListener('change', applyFilters);
        });
        el('filter-search').addEventListener('input', applyFilters);
        el('filter-reset').addEventListener('click', window.__archivReset);
        applyFilters();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', render);
    } else {
        render();
    }
})();
