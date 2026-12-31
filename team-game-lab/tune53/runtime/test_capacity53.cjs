const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict')
const text = fs.readFileSync(__dirname + '/mc_bridge.js','utf8')
const cap = vm.runInNewContext(text.slice(text.indexOf('function inventoryCapacity'),text.indexOf('function worldState'))+'\ninventoryCapacity')
const inventory = {emptySlotCount:()=>0,items:()=>[
  {name:'rock',count:11,stackSize:64},{name:'rock',count:60,stackSize:64},
  {name:'axe',count:1,stackSize:1},{name:'unknown',count:1}]}
assert.equal(cap(inventory).free,0)
assert.deepEqual({...cap(inventory).room},{rock:57})
assert.equal(cap({}),null)
console.log('OK inventory capacity observations')
