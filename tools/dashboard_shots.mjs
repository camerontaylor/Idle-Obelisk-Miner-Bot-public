// tools/dashboard_shots.mjs - dashboard screenshots with real phone emulation.
//
// Headless Chrome's --window-size cannot go below 500 px on macOS, so a
// "390 px" --screenshot is a cropped 500 px layout. This drives Chrome through
// the DevTools protocol instead (device metrics, touch), with Node's built-in
// fetch and WebSocket: no dependencies. Point it at tools/dashboard_preview.py,
// never at the live bot when a step clicks something.
//
// Usage:
//   node tools/dashboard_shots.mjs <out-dir> '<json steps>'
// Each step: {name, width, height, mobile, scale, url, load, eval, wait, full, maxh, print, noshot}
//   url    navigate first (a URL that differs only in its #hash does not reload)
//   eval   JavaScript run in the page (may return a promise); print logs its result
//   full   capture the whole page (fixed elements such as the pause dock then sit mid-page)
// Example (preview on port 6099):
//   node tools/dashboard_shots.mjs /tmp/shots '[
//     {"name":"home","width":390,"height":844,"mobile":true,"url":"http://127.0.0.1:6099/#home"},
//     {"name":"widths","noshot":true,"print":true,"width":390,"height":844,"mobile":true,
//      "eval":"document.documentElement.scrollWidth"}]'
import {spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const [outDir, stepsJson] = process.argv.slice(2);
if (!outDir || !stepsJson) { console.error('usage: node tools/dashboard_shots.mjs <out-dir> <json steps>'); process.exit(2); }
const steps = JSON.parse(stepsJson);
mkdirSync(outDir, {recursive: true});
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const port = 9333 + Math.floor(Math.random() * 500);
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${port}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), 'dashboard-shots-'))}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
try {
  let target;
  for (let i = 0; i < 40 && !target; i++) {
    await sleep(250);
    try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch {}
  }
  if (!target) throw new Error('Chrome did not start (set CHROME to its binary)');
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(resolve => ws.addEventListener('open', resolve));
  let id = 0;
  const pending = new Map();
  ws.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) { pending.get(message.id)(message); pending.delete(message.id); }
  });
  const send = (method, params = {}) => new Promise(resolve => {
    const call = ++id; pending.set(call, resolve); ws.send(JSON.stringify({id: call, method, params}));
  });
  await send('Page.enable');
  await send('Runtime.enable');
  for (const step of steps) {
    await send('Emulation.setDeviceMetricsOverride',
      {width: step.width, height: step.height, deviceScaleFactor: step.scale || 1, mobile: !!step.mobile});
    await send('Emulation.setTouchEmulationEnabled', {enabled: !!step.mobile});
    if (step.url) { await send('Page.navigate', {url: step.url}); await sleep(step.load || 2500); }
    if (step.eval) {
      const reply = await send('Runtime.evaluate', {expression: step.eval, awaitPromise: true, returnByValue: true});
      if (step.print) console.log(step.name, JSON.stringify(reply.result?.result?.value ?? reply.result?.exceptionDetails?.text));
    }
    await sleep(step.wait || 400);
    if (!step.name || step.noshot) continue;
    const params = {format: 'png'};
    if (step.full) {
      const size = (await send('Page.getLayoutMetrics')).result.cssContentSize;
      params.clip = {x: 0, y: 0, width: size.width, height: Math.min(size.height, step.maxh || 4000), scale: 1};
      params.captureBeyondViewport = true;
    }
    const shot = await send('Page.captureScreenshot', params);
    writeFileSync(join(outDir, `${step.name}.png`), Buffer.from(shot.result.data, 'base64'));
  }
  ws.close();
} finally {
  chrome.kill();
}
