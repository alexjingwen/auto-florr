'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const src = fs.readFileSync(__dirname + '/mc_bridge.js', 'utf8');
const bearing = vm.runInNewContext(src.slice(src.indexOf('function bearing('), src.indexOf('let acting=')) + '\nbearing');
const observer = {position: {x: 2, z: 3}, yaw: 0};
const enemy = (x,z) => ({position: {x: 2+x, z: 3+z}});
assert.equal(bearing(observer, null), null);
assert.equal(bearing(observer, enemy(0,0)), '同一垂线');
for (const [x,z,label] of [[0,-1,'前'],[1,-1,'右前'],[1,0,'右'],[1,1,'右后'],[0,1,'后'],[-1,1,'左后'],[-1,0,'左'],[-1,-1,'左前']])
  assert.equal(bearing(observer,enemy(x,z)),label);
observer.yaw = Math.PI/2;
assert.equal(bearing(observer, enemy(-1,0)), '前');
assert.equal(bearing(observer, enemy(0,-1)), '右');
console.log('OK relative enemy bearing');
