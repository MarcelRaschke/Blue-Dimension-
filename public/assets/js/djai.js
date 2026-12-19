/* DJ AI: Set-Generator + "Ask the Archive" Chatbot.
 * Läuft komplett offline im Browser – keine APIs, keine Keys. */
(function () {
    'use strict';

    /* ---------- Set-Generator ---------- */

    var ENERGY = {
        build: { label: 'lang ansteigend', words: 'geduldigem Aufbau, langen Übergängen und frühen Hypnotic-Phasen' },
        wave: { label: 'wellenförmig', words: 'abwechselnden Spannungs- und Release-Phasen, Breaks als Atempausen' },
        peak: { label: 'peak-time', words: 'früh gezogener Peak, dichter Layering und kurzen, präzisen Blends' }
    };
    var STYLES = {
        progressive: 'Progressive House',
        techno: 'Techno',
        electro: 'Electro',
        hybrid: 'Progressive / Techno / Electro'
    };

    function generateSet(p) {
        var style = STYLES[p.style] || STYLES.hybrid;
        var en = ENERGY[p.energy] || ENERGY.build;
        var dur = parseInt(p.duration, 10) || 2;
        var venue = p.venue.trim() || 'der Location';

        var hours = [];
        for (var i = 0; i < dur; i++) {
            var t0 = i, t1 = i + 1;
            var phase;
            if (p.energy === 'peak') {
                phase = i === 0 ? 'Öffnung und Basis-Energie' :
                        i === dur - 1 ? 'Peak-Phasen und gebündelter Schluss' :
                        'Hochphase mit verdichtetem Layering';
            } else if (p.energy === 'wave') {
                phase = i % 2 === 0 ? 'Spannungsaufbau (' + style + '-Dynamik)' : 'Release und melodische Öffnung';
            } else {
                phase = i === 0 ? 'Öffnung: reduzierte Grooves, Filter-Moves' :
                        i === dur - 1 ? 'Ausklang: langsames Zurücknehmen, Outro-Dramaturgie' :
                        'steigende Spannung, hypnotische Loops, längere Blends';
            }
            hours.push({ h: t0 + '–' + t1 + 'h', phase: phase });
        }

        var plan = hours.map(function (x) {
            return '· ' + x.h + ' — ' + x.phase;
        }).join('\n');

        var text =
            '„' + (p.title.trim() || 'Untitled Blue Dimension') + '“\n' +
            style + ' · ' + dur + 'h · ' + venue + ' · Energie: ' + en.label + '\n\n' +
            'Ein ' + dur + '-stündiger Set mit ' + en.words + '. Die Auswahl folgt der klassischen ' +
            'Jesse-Jay-Dramaturgie: Opening, Peak und Outro bekommen dieselbe Aufmerksamkeit – ' +
            'der Verlauf einer Nacht wird kuratorisch gedacht, nicht trackbasiert.\n\n' +
            'Timing-Plan:\n' + plan + '\n\n' +
            'Format: Vinyl-rooted, CDJ-connected. Geeignet für Clubnächte, Opening, Peak-Time, ' +
            'Closing oder All Night Long.';

        return text;
    }

    function initGenerator() {
        var form = document.getElementById('djai-form');
        var out = document.getElementById('djai-output');
        if (!form) return;
        form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var val = function (id) { return document.getElementById(id).value; };
            var set = generateSet({
                title: val('set-title'),
                style: val('set-style'),
                energy: val('set-energy'),
                duration: val('set-duration'),
                venue: val('set-venue')
            });
            out.textContent = set;
            out.hidden = false;
            document.getElementById('djai-copy').hidden = false;
        });
        var copyBtn = document.getElementById('djai-copy');
        copyBtn.addEventListener('click', function () {
            navigator.clipboard.writeText(out.textContent).then(function () {
                copyBtn.textContent = 'Kopiert ✓';
                setTimeout(function () { copyBtn.textContent = 'Beschreibung kopieren'; }, 2000);
            });
        });
    }

    /* ---------- Ask the Archive Chatbot ---------- */

    var KB = [
        { k: ['wer', 'bio', 'jesse jay', 'dj'], a: 'DJ Jesse Jay ist ein elektronischer DJ aus Zürich, aktiv seit 1997. Sein Stil verbindet Progressive House, Techno und Electro mit geduldiger Spannungsführung und langen Übergängen.' },
        { k: ['blue dimension', 'sendung', 'radio'], a: 'Blue Dimension ist das Langformat von DJ Jesse Jay auf Radio LoRa (97.5 MHz, Zürich), traditionell Do 00:00–06:00. Alle dokumentierten Folgen findest du im Archiv.' },
        { k: ['archiv', 'folge', 'folgen', '2003', '2004', '2010'], a: 'Das Archiv enthält 25 dokumentierte Einträge von 2003 bis heute – u. a. „josefs ruhe special“ (2003), „groovy deep\'n\'progress“ und „5min hiphop / 355min electro space“ (2010). Nutze die Filter auf der Archiv-Seite.' },
        { k: ['booking', 'buchen', 'anfragen', 'gage', 'kontakt'], a: 'Booking läuft über die Booking-Seite: Clubnächte, Opening, Peak-Time, Closing, All Night Long sowie Radiospecials. Kontakt: djjessejay.ch bzw. SoundCloud.' },
        { k: ['epk', 'presse', 'medien', 'foto'], a: 'Presse-Downloads, Kurzbiografie (DE/EN) und Fakten gibt es auf der EPK-Seite.' },
        { k: ['soundcloud', 'hören', 'hoeren', 'musik'], a: 'Aktuelle Sendungen und Sets gibt es auf SoundCloud (soundcloud.com/jessejay) – verlinkt auf der Musik-Seite.' },
        { k: ['lora'], a: 'Radio LoRa ist das Zürcher Freie Radio auf 97.5 MHz – Heimat von Blue Dimension. Mehr: lora.ch' },
        { k: ['venue', 'club', 'aera', 'labyrinth', 'dachkantine', 'gespielt', 'referenz'], a: 'Zürcher Referenzräume: Aera, Labyrinth, SpiderGalaxy, Take A Dance, Hermetschloo und Dachkantine.' },
        { k: ['ai', 'ki', 'set', 'generator'], a: 'Der Set-Generator oben erzeugt dramaturgische Set-Beschreibungen mit Timing-Plan – komplett offline, inspiriert von Jesse Jays Longform-Dramaturgie.' },
        { k: ['stil', 'genre', 'progressive', 'techno', 'electro'], a: 'Stil: Progressive House, Techno und Electro – langform-orientiert, vinyl-rooted, CDJ-connected, dramaturgisch statt rein trackbasiert.' },
        { k: ['zeit', 'wann', 'uhrzeit'], a: 'Blue Dimension: Donnerstag 00:00–06:00 auf Radio LoRa.' }
    ];
    var FALLBACK = 'Dazu habe ich nichts im Archiv. Frag mich nach Bio, Blue Dimension, Archiv-Folgen, Stil, Booking, EPK oder Radio LoRa.';

    function answer(q) {
        var s = q.toLowerCase();
        var best = null, bestScore = 0;
        KB.forEach(function (item) {
            var score = 0;
            item.k.forEach(function (kw) { if (s.indexOf(kw) !== -1) score += kw.length; });
            if (score > bestScore) { bestScore = score; best = item; }
        });
        return best ? best.a : FALLBACK;
    }

    function addMsg(who, text) {
        var box = document.getElementById('chat-log');
        var p = document.createElement('p');
        p.className = 'chat-msg chat-' + who;
        p.textContent = (who === 'bot' ? 'DJ AI: ' : 'Du: ') + text;
        box.appendChild(p);
        box.scrollTop = box.scrollHeight;
    }

    function initChat() {
        var form = document.getElementById('chat-form');
        var input = document.getElementById('chat-input');
        if (!form) return;
        document.querySelectorAll('.chat-chip').forEach(function (chip) {
            chip.addEventListener('click', function () {
                input.value = chip.textContent;
                form.dispatchEvent(new Event('submit'));
            });
        });
        addMsg('bot', 'Hallo! Ich bin die DJ AI von Blue Dimension. Frag mich nach dem Archiv, der Biografie, Blue Dimension, Booking oder Stil.');
        form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var q = input.value.trim();
            if (!q) return;
            addMsg('user', q);
            input.value = '';
            setTimeout(function () { addMsg('bot', answer(q)); }, 200);
        });
    }

    function boot() { initGenerator(); initChat(); }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
