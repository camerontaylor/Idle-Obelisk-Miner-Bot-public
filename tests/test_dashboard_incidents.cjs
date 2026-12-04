// Incident viewer timeline sync logic (pure functions, no browser).
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const T=require('../web/static/js/incident-timeline.js');

const frames=[{ts:10,slot:'a'},{ts:12,slot:'b'},{ts:11,slot:'a'},{ts:15,slot:'a'}];

test('frames are filtered by slot and sorted',()=>{
  assert.deepEqual(T.filterFrames(frames,'a').map(f=>f.ts),[10,11,15]);
  assert.equal(T.filterFrames(frames,'all').length,4);
  assert.deepEqual(T.slotsOf(frames),['a','b']);
});

test('frame index is the newest frame at or before t',()=>{
  const f=T.filterFrames(frames,'a');
  assert.equal(T.frameIndexAt(f,9),0);
  assert.equal(T.frameIndexAt(f,10),0);
  assert.equal(T.frameIndexAt(f,10.99),0);
  assert.equal(T.frameIndexAt(f,11),1);
  assert.equal(T.frameIndexAt(f,99),2);
  assert.equal(T.frameIndexAt([],5),-1);
});

test('input points: swipe start/end, path points, junk ignored',()=>{
  assert.deepEqual(T.inputPoints({kind:'input',args:['swipe','5','6','5','6','90']}),[{x:5,y:6}]);
  assert.deepEqual(T.inputPoints({kind:'input',args:['swipe','5','6','50','60','90']}),[{x:5,y:6},{x:50,y:60,end:true}]);
  assert.deepEqual(T.inputPoints({kind:'path',args:['(248, 834, 260)','(250, 830, 260)']}),[{x:248,y:834},{x:250,y:830}]);
  assert.deepEqual(T.inputPoints({kind:'input',args:['keyevent','4']}),[]);
});

test('taps fade over one second and never show before they happen',()=>{
  const inputs=[{ts:100,kind:'input',args:['swipe','1','2','1','2','50']}];
  assert.equal(T.activeInputs(inputs,99.9).length,0);
  assert.equal(T.activeInputs(inputs,100)[0].alpha,1);
  assert.ok(Math.abs(T.activeInputs(inputs,100.5)[0].alpha-0.5)<1e-9);
  assert.equal(T.activeInputs(inputs,101).length,0);
});

test('log range selects rows within the window around t',()=>{
  const rows=T.sortedLog([{ts:5},{ts:1},{msg:'no ts'},{ts:2},{ts:3},{ts:9}]);
  assert.deepEqual(rows.map(r=>r.ts),[1,2,3,5,9]);
  assert.deepEqual(T.logRange(rows,2.5,1),[1,3]);
  assert.deepEqual(T.logRange(rows,7,1),[4,4]);
  assert.deepEqual(T.logRange(rows,9,1),[4,5]);
});

test('playback clock advances in real time and clamps',()=>{
  assert.equal(T.advance(10,0.5,10,15),10.5);
  assert.equal(T.advance(14.9,1,10,15),15);
  assert.equal(T.advance(10,-1,10,15),10);
});

test('card markup has every element the viewer script looks up',()=>{
  const html=readFileSync(join(__dirname,'../web/templates/index.html'),'utf8');
  const js=readFileSync(join(__dirname,'../web/static/js/dashboard-incidents.js'),'utf8');
  for(const [,id] of js.matchAll(/\$\('([a-z-]+)'\)/g))assert.ok(html.includes(`id="${id}"`),id);
  assert.ok(html.indexOf('incident-timeline.js')<html.indexOf('dashboard-incidents.js'));
});
