import { useState } from 'react';
import { BarChart3, Clock, Music, Play, Radio, Search } from 'lucide-react';
import archive from '../data/archive.json';

const numberFormat = new Intl.NumberFormat('de-CH');
const hoursFormat = new Intl.NumberFormat('de-CH', { maximumFractionDigits: 1 });

const POPULAR_PLAYS = 1000;
const MARATHON_SECONDS = 5 * 3600;
const PREVIEW_ROWS = 10;

const SORTS = {
  plays: { label: 'Plays', compare: (a, b) => b.plays - a.plays },
  duration: { label: 'Dauer', compare: (a, b) => b.durationSec - a.durationSec },
  recent: { label: 'Neueste', compare: (a, b) => a.nr - b.nr },
};

const totalPlays = archive.reduce((sum, set) => sum + set.plays, 0);
const totalHours = archive.reduce((sum, set) => sum + set.durationSec, 0) / 3600;
const maxPlays = Math.max(...archive.map((set) => set.plays));

const playsByAge = [];
for (const set of archive) {
  let group = playsByAge.find((entry) => entry.age === set.age);
  if (!group) {
    group = { age: set.age, sets: 0, plays: 0 };
    playsByAge.push(group);
  }
  group.sets += 1;
  group.plays += set.plays;
}
const ageInMonths = (label) => {
  const [amount, unit] = label.split(' ');
  return Number(amount) * (unit.startsWith('J') ? 12 : 1);
};
playsByAge.sort((a, b) => ageInMonths(a.age) - ageInMonths(b.age));
const maxAgePlays = Math.max(...playsByAge.map((group) => group.plays));

function StatCard({ label, value, unit = '', icon: Icon }) {
  return (
    <div className="bg-dark-bg rounded p-4 border border-dark-border hover:border-neon-cyan transition-colors">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs text-gray-500 mb-2">{label}</p>
          <p className="text-2xl font-bold font-mono">
            {value}
            {unit && <span className="text-lg text-gray-400 ml-1">{unit}</span>}
          </p>
        </div>
        <Icon className="w-6 h-6 shrink-0 text-neon-cyan opacity-60" />
      </div>
    </div>
  );
}

export default function ArchiveStats() {
  const [sortKey, setSortKey] = useState('plays');
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);

  const needle = query.trim().toLowerCase();
  const matches = archive
    .filter((set) => set.title.toLowerCase().includes(needle))
    .sort(SORTS[sortKey].compare);
  const rows = showAll ? matches : matches.slice(0, PREVIEW_ROWS);

  return (
    <div className="metric-card">
      <h2 className="text-xl font-semibold mb-1 flex items-center gap-2">
        <Radio className="w-5 h-5 text-neon-magenta" />
        Set-Archiv
      </h2>
      <p className="text-xs text-gray-500 mb-4">
        Quelle: Archiv-Export (CSV), {archive.length} Sets. Das Alter entspricht dem Zeitpunkt des Exports.
      </p>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatCard label="Sets" value={numberFormat.format(archive.length)} icon={Music} />
        <StatCard label="Spielzeit" value={hoursFormat.format(totalHours)} unit="h" icon={Clock} />
        <StatCard label="Plays gesamt" value={numberFormat.format(totalPlays)} icon={Play} />
        <StatCard
          label={`Sets ab ${numberFormat.format(POPULAR_PLAYS)} Plays`}
          value={archive.filter((set) => set.plays >= POPULAR_PLAYS).length}
          icon={BarChart3}
        />
        <StatCard
          label="Sets ab 5 h"
          value={archive.filter((set) => set.durationSec >= MARATHON_SECONDS).length}
          icon={Clock}
        />
      </div>

      <div className="mt-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <h3 className="text-sm font-semibold text-gray-300">Sets</h3>
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative">
              <Search className="w-4 h-4 text-gray-500 absolute left-2 top-1/2 -translate-y-1/2" />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Titel suchen"
                aria-label="Sets nach Titel durchsuchen"
                className="bg-dark-bg border border-dark-border rounded pl-8 pr-2 py-1 text-xs focus:border-neon-cyan outline-none"
              />
            </label>
            {Object.entries(SORTS).map(([key, { label }]) => (
              <button
                key={key}
                type="button"
                aria-pressed={sortKey === key}
                onClick={() => setSortKey(key)}
                className={`px-3 py-1 text-xs rounded border ${
                  sortKey === key
                    ? 'border-neon-cyan text-neon-cyan'
                    : 'border-dark-border text-gray-400 hover:border-neon-cyan'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <ul className="space-y-2">
          {rows.map((set) => (
            <li key={set.slug} className="bg-dark-bg rounded p-3 border border-dark-border">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm truncate" title={set.title}>
                  {set.title}
                </span>
                <span className="text-sm font-mono text-neon-cyan shrink-0">
                  {numberFormat.format(set.plays)}
                </span>
              </div>
              <div className="mt-2 h-1 rounded bg-dark-border">
                <div
                  className="h-1 rounded bg-neon-purple"
                  style={{ width: `${(set.plays / maxPlays) * 100}%` }}
                />
              </div>
              <p className="mt-1 text-xs text-gray-500 font-mono">
                {set.duration} · {set.age}
              </p>
            </li>
          ))}
          {rows.length === 0 && <li className="text-xs text-gray-500">Kein Set gefunden.</li>}
        </ul>

        {matches.length > PREVIEW_ROWS && (
          <button
            type="button"
            onClick={() => setShowAll((value) => !value)}
            className="mt-3 px-3 py-1 text-xs rounded border border-dark-border text-gray-400 hover:border-neon-cyan"
          >
            {showAll ? 'Weniger anzeigen' : `Alle ${matches.length} anzeigen`}
          </button>
        )}
      </div>

      <div className="mt-6 pt-4 border-t border-dark-border">
        <h3 className="text-sm font-semibold text-gray-300 mb-3">Plays nach Alter der Aufnahme</h3>
        <ul className="space-y-1">
          {playsByAge.map((group) => (
            <li key={group.age} className="flex items-center gap-3 text-xs">
              <span className="w-14 text-gray-500 font-mono shrink-0">{group.age}</span>
              <div className="flex-1 h-2 rounded bg-dark-border">
                <div
                  className="h-2 rounded bg-neon-cyan"
                  style={{ width: `${(group.plays / maxAgePlays) * 100}%` }}
                />
              </div>
              <span className="w-28 text-right font-mono text-gray-400 shrink-0">
                {numberFormat.format(group.plays)} ({group.sets})
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-gray-500">Klammer: Anzahl Sets in der Altersgruppe.</p>
      </div>
    </div>
  );
}
