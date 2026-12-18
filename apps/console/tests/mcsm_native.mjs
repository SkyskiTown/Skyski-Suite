import fs from 'node:fs';
import ts from 'typescript';
import assert from 'node:assert/strict';
const source=fs.readFileSync(process.env.MCSM_SSO_SOURCE,'utf8');
const patched=source.replace('from "../setting"','from "./setting.mjs"').replace('from "./log"','from "./log.mjs"');
assert.notEqual(patched,source);
const compiled=ts.transpileModule(patched,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
fs.writeFileSync(new URL('./native-sso.mjs',import.meta.url),compiled);
fs.writeFileSync(new URL('./setting.mjs',import.meta.url),'export const systemConfig=JSON.parse(process.env.MCSM_TEST_CONFIG);');
fs.writeFileSync(new URL('./log.mjs',import.meta.url),'export const logger={info(){},error(){},warn(){}};');
const m=await import('./native-sso.mjs');
const [action,arg]=process.argv.slice(2);
if(action==='authorize'){
  const state=m.generateState(),nonce=m.generateNonce(),verifier=m.generateCodeVerifier();
  const callback=m.getCallbackUrl();
  const url=await m.buildAuthorizationUrl(state,nonce,verifier,callback);
  console.log(JSON.stringify({url,state,nonce,verifier,callback}));
}else if(action==='callback'){
  const v=JSON.parse(arg);
  const result=await m.handleOIDCCallback(new URL(v.url),v.state,v.nonce,v.verifier);
  console.log(JSON.stringify(result));
}else throw new Error('Unknown test action');
