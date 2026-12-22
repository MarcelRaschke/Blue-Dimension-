#!/usr/bin/env node
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const defaultOutput = fileURLToPath(new URL('../src/data/archive.json', import.meta.url));
const [input, output = defaultOutput] = process.argv.slice(2);

if (!input) {
  console.error('Usage: node scripts/csv-to-archive.mjs <archive-export.csv> [output.json]');
  process.exit(1);
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;

  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          quoted = false;
        }
      } else {
        field += c;
      }
    } else if (c === '"') {
      quoted = true;
    } else if (c === ',') {
      row.push(field);
      field = '';
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else {
      field += c;
    }
  }
  if (field !== '' || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows;
}

function durationToSeconds(value) {
  const parts = value.split(':').map(Number);
  if (parts.length < 2 || parts.length > 3 || parts.some((p) => !Number.isInteger(p) || p < 0)) {
    throw new Error(`Ungültige Dauer: "${value}"`);
  }
  return parts.reduce((total, part) => total * 60 + part, 0);
}

const [header, ...body] = parseCsv(readFileSync(input, 'utf8').replace(/^\uFEFF/, ''));
const column = (name) => {
  const index = header.indexOf(name);
  if (index === -1) throw new Error(`Spalte fehlt: ${name}`);
  return index;
};
const col = {
  nr: column('#'),
  title: column('Titel'),
  slug: column('Slug'),
  plays: column('Plays'),
  duration: column('Dauer'),
  age: column('Alter'),
};

const sets = body
  .filter((row) => row.length > 1)
  .map((row) => {
    const plays = Number(row[col.plays]);
    if (!Number.isInteger(plays) || plays < 0) {
      throw new Error(`Ungültige Plays in Zeile "${row[col.title]}": "${row[col.plays]}"`);
    }
    return {
      nr: Number(row[col.nr]),
      title: row[col.title],
      slug: row[col.slug],
      plays,
      duration: row[col.duration],
      durationSec: durationToSeconds(row[col.duration]),
      age: row[col.age],
    };
  });

writeFileSync(output, `${JSON.stringify(sets, null, 2)}\n`);
console.log(`${sets.length} Sets nach ${output} geschrieben`);
