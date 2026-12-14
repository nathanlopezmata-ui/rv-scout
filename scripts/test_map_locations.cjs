// Offline map regression: real-city coordinates and conflicting listing locations.
const fs=require("fs"),vm=require("vm"),assert=require("assert");
const html=fs.readFileSync("site/index.html","utf8");
const start=html.indexOf("function identifyLocation(x){");
const end=html.indexOf("\nfunction miles(loc){",start);
assert(start>0&&end>start,"Map location function must be present");
const clean=s=>s.normalize("NFKD").replace(/[\\u0300-\\u036f]/g,"").toLowerCase().replace(/[.'’]/g,"").replace(/[^a-z0-9]+/g," ").trim();
const cities=[
  {city:"Moose Lake",state:"MN",lat:46.454,lon:-92.761},
  {city:"Brainerd",state:"MN",lat:46.358,lon:-94.201},
  {city:"Clinton",state:"MO",lat:38.368,lon:-93.778}
];
const cityIndex=new Map(cities.map(x=>[clean(x.city)+"|"+x.state,x]));
const stateNames=new Map([["MN","MN"],["Minnesota","MN"],["MO","MO"],["Missouri","MO"]]);
const sandbox={cityIndex,stateNames,clean,individual:()=>true,Map,RegExp};
vm.runInNewContext(html.slice(start,end),sandbox);
const find=sandbox.identifyLocation;
function rv(title,snippet){return {title,snippet};}
assert.equal(find(rv("Used 2020 Heritage Glen 356QB | Moose Lake, MN","Location: Moose Lake, MN")).city,"Moose Lake");
assert.equal(find(rv("Used 2020 Heritage Glen 356QB | Moose Lake, MN","Location: Brainerd, MN")),null,"conflicting seller city must not create pin");
assert.equal(find(rv("Used 2020 Heritage Glen 356QB","Location: Clinton, MO")).city,"Clinton");
assert.equal(find(rv("Used 2020 Heritage Glen 356QB","Location: Clinton, MO\nLocation: Brainerd, MN")),null,"two explicit locations are ambiguous");
assert.equal(find(rv("Used 2020 Heritage Glen 356QB","No city listed")),null);
assert.equal(find({...rv("Used RV",""),seller_locations:["Clinton, MO"]}).city,"Clinton");
assert.equal(find({...rv("Used RV | Brainerd, MN",""),seller_locations:["Clinton, MO"]}),null);
assert.equal(find({...rv("Used RV",""),seller_locations:["Unresolved, MN"]}),null);
console.log("Eight offline location tests passed");
