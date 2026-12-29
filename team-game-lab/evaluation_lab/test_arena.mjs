import {readFileSync} from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";

function arena(){
  const view={getContext:()=>({})};
  const source=readFileSync(new URL("./arena.html",import.meta.url),"utf8").split("<script>")[1].split("</script>")[0];
  const ctx=vm.createContext({document:{querySelector:()=>view},window:{},addEventListener:()=>{}});
  vm.runInContext(source,ctx);
  return (target,events)=>{
    ctx.target=target;
    ctx.log=events;
    return vm.runInContext("state={p:[80,30],t:target,menu:true}; events=log; window.receipt()",ctx);
  };
}
test("missing target plus pointer movement still produces a receipt",()=>{
  const receive=arena();
  const result=receive(null,[{name:"mousemove",x:45,y:52}]);
  assert.equal(result.inside,false);
  assert.equal(result.aimed,false);
});
test("both ends of a primary click must be on the label",()=>{
  const receive=arena();
  const down={name:"mousedown",x:110,y:75,key:"LB"};
  const up={...down,name:"mouseup"};
  assert.equal(receive([125,75],[down,up]).inside,true);
  assert.equal(receive([125,75],[down,{...up,x:347}]).inside,false);
  assert.equal(receive([125,75],[{...down,key:"RB"},up]).inside,false);
  assert.equal(receive(null,[down,up]).inside,false);
});
