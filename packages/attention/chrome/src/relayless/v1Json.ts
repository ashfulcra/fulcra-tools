// Shared strict JSON validation. No imports from the transport or schema graph.
export class V1HttpError extends Error {
  constructor(readonly code:string, readonly status?:number) {
    super("Attention v1 request could not be verified. Keep the queued data and try again.");
    this.name="V1HttpError";
  }
}
export function fail(code:string):never {throw new V1HttpError(code);}
/** Reject JSON.stringify's silent coercions before any await or request. */
export function snapshotV1JSON(value:unknown,maxBytes:number):unknown {
  const stack=new Set<object>();let nodes=0,bytes=0;
  const spend=(count:number)=>{bytes+=count;if(bytes>maxBytes)fail("body_limit");};
  const stringSize=(text:string)=>{
    spend(2);
    for(let i=0;i<text.length;i++) {
      const code=text.charCodeAt(i);
      if(code>=0xd800&&code<=0xdbff) {
        const next=text.charCodeAt(++i);
        if(!(next>=0xdc00&&next<=0xdfff))fail("invalid_json");
        spend(4);
      }else if(code>=0xdc00&&code<=0xdfff)fail("invalid_json");
      else if(code<32)spend([8,9,10,12,13].includes(code)?2:6);
      else if(code===34||code===92)spend(2);
      else spend(code<128?1:code<2048?2:3);
    }
  };
  const visit=(item:unknown,depth:number):unknown=>{
    if(++nodes>100000||depth>64)fail("invalid_json");
    if(item===null||typeof item==="boolean"){spend(item===false?5:4);return item;}
    if(typeof item==="string") {
      if(item.length>maxBytes)fail("invalid_json");stringSize(item);return item;
    }
    if(typeof item==="number") {
      if(!Number.isFinite(item)||(Number.isInteger(item)&&!Number.isSafeInteger(item)))fail("invalid_json");
      spend(String(item).length);return item;
    }
    if(!item||typeof item!=="object"||stack.has(item)||Object.getOwnPropertySymbols(item).length)fail("invalid_json");
    const array=Array.isArray(item);
    if(!array&&![Object.prototype,null].includes(Object.getPrototypeOf(item)))fail("invalid_json");
    const keys=Object.getOwnPropertyNames(item);
    if(array&&(item.length>100000||keys.length!==item.length+1))fail("invalid_json");
    spend(2+Math.max(0,(array?item.length:keys.length)-1));
    stack.add(item);
    const result:unknown[]=[],record:Record<string,unknown>=Object.create(null);
    for(const key of keys) {
      if(array&&key==="length")continue;
      if(!array){stringSize(key);spend(1);}
      const descriptor=Object.getOwnPropertyDescriptor(item,key);
      if(!descriptor?.enumerable||!Object.hasOwn(descriptor,"value"))fail("invalid_json");
      if(array) {
        if(!/^(0|[1-9][0-9]*)$/.test(key)||Number(key)>=item.length)fail("invalid_json");
        result[Number(key)]=visit(descriptor.value,depth+1);
      }else record[key]=visit(descriptor.value,depth+1);
    }
    stack.delete(item);return array?result:record;
  };
  const result=visit(value,0);
  if(encoder.encode(JSON.stringify(result)).length>maxBytes)fail("body_limit");
  return result;
}
/** Parse bounded JSON and reject duplicate keys, including escaped aliases.
 * JSON.parse establishes grammar first; the token walk only tracks key scopes.
 * Its failures are always static and never expose retained provider text. */
export function parseV1JSON(text:string):unknown {
  let result:unknown;try{result=JSON.parse(text);}catch{return fail("invalid_json");}
  const tokens=/"(?:[^"\\]|\\[\s\S])*"|[{}\[\],:]/g;
  const stack:{object:boolean;key:boolean;seen:Set<string>}[]=[];let match:RegExpExecArray|null,count=0;
  while((match=tokens.exec(text))) {
    // Punctuation/keys consume multiple tokens per JSON value. The separate
    // snapshot walk still bounds values at100,000 (including owned inventories).
    if(++count>400000)fail("invalid_json");const token=match[0],top=stack.at(-1);
    if(token==="{"||token==="["){if(stack.length>=64)fail("invalid_json");stack.push({object:token==="{",key:token==="{",seen:new Set()});}
    else if(token==="}"||token==="]")stack.pop();
    else if(token===","){if(top?.object)top.key=true;}
    else if(token.startsWith('"')&&top?.object&&top.key) {
      const key=JSON.parse(token) as string;if(top.seen.has(key))fail("invalid_json");top.seen.add(key);top.key=false;
    }
  }
  return result;
}
const encoder = new TextEncoder();
