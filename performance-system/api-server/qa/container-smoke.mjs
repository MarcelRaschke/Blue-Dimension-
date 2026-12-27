import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';

const base = process.env.SMOKE_BASE_URL || 'http://127.0.0.1:5000';
assert.match(process.version, /^v26\./);
const request = async (path, method = 'GET', body, code = 200) => {
  const response = await fetch(base + path, {
    method, ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }), signal: AbortSignal.timeout(5000),
  });
  assert.equal(response.status, code, method + ' ' + path);
  return response.json();
};
for (let i = 0; ; i++) {
  try {
    assert.equal((await request('/health')).status, 'healthy');
    break;
  } catch (err) {
    if (i === 29) throw err;
    await delay(1000);
  }
}
const track = { track: 'Node 26 smoke fixture', artist: 'Test only', bpm: 122, duration: 12000 };
if (!process.argv.includes('--verify-existing')) {
  await request('/metadata', 'POST', {}, 400);
  assert.equal((await request('/metadata', 'POST', track)).metadata.track, track.track);
  assert.equal((await request('/session/start', 'POST')).status, 'started');
  await request('/session/start', 'POST', undefined, 400);
  assert.equal((await request('/metrics', 'POST', { cpuUsage: 10, activeListeners: 2, sampleRate: 48000 }, 201)).status, 'recorded');
  assert.equal((await request('/session/end', 'POST', { totalListeners: 2, peakListeners: 2, tracksPlayed: 1 })).status, 'ended');
}
assert.equal((await request('/metadata')).track, track.track);
assert.equal((await request('/history')).tracks[0].track, track.track);
assert.ok((await request('/analytics')).stats.total_sessions >= 1);
assert.equal((await request('/config')).database.endsWith('.sqlite'), true);
await request('/not-a-real-endpoint', 'GET', undefined, 404);
console.log('Node 26 API smoke passed', process.version, process.argv.includes('--verify-existing') ? 'after restart' : 'initial');
