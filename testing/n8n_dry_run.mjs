// Dry-runs the 20 exported n8n workflows against a running InsightFlow API, without n8n.
//
//   node testing/n8n_dry_run.mjs http://127.0.0.1:8010 <API_KEY>      run every workflow against the real API
//   node testing/n8n_dry_run.mjs --check [dir]                        only compile every expression and Code node
//
// It walks each workflow's connections like n8n does (executionOrder v1, depth-first) and really executes: Code nodes (the exact
// jsCode), IF / Switch / Split Out / Merge / Set nodes, every n8n expression ({{ ... }}), Wait nodes (resumed with a webhook body),
// Execute Workflow sub-workflow calls (the child workflow is run), error outputs, and every HTTP Request to the InsightFlow API
// (the API URL in the JSON is swapped for the local one). HTTP calls are NOT mocked.
// STUBBED (reported as such): Slack and Gmail (payload validated and recorded), Groq/Gemini LLM chains and agents (deterministic
// output, checked against the workflow's structured-output schema), n8n's own API (WF-19 execution retry), POST .../retrain.
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const argv = process.argv.slice(2);
const DIR = path.join(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, '$1')), '..', 'n8n', 'workflows');
const BUILD_APIS = [
  process.env.N8N_BUILD_API,
  'https://insightflow-api.onrender.com',
  'http://localhost:8000',
  'http://127.0.0.1:8000',
  'http://localhost:8010',
  'http://127.0.0.1:8010',
  'http://host.docker.internal:8000',
  'http://backend:8000',
].filter(Boolean);
const CHECK = argv[0] === '--check';
const API = CHECK ? '' : (argv[0] ?? 'http://127.0.0.1:8010');
const KEY = CHECK ? '' : (argv[1] ?? process.env.API_KEY);
const WFDIR = CHECK && argv[1] ? argv[1] : DIR;
let failures = 0;
const log = (...a) => console.log(...a);
const fail = (m) => { failures++; console.log('   FAIL', m); };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

// ---------------------------------------------------------------- loading
const FILES = fs.readdirSync(WFDIR).filter(f => /^\d\d\s*-\s*.*\.json$/.test(f)).sort();
const WFS = {};          // file -> { wf, byName }
const BY_ID = {};        // workflow id -> file
for (const f of FILES) {
  const wf = JSON.parse(fs.readFileSync(path.join(WFDIR, f), 'utf8'));
  if (!CHECK) for (const n of wf.nodes) if (n.name === 'Config' && n.parameters.jsCode) n.parameters.jsCode = n.parameters.jsCode.replace('CHANGE_ME_manager_username', 'dryrun_manager');   // the value an operator sets after import
  WFS[f] = { wf, byName: Object.fromEntries(wf.nodes.map(n => [n.name, n])) };
  BY_ID[wf.id] = f;
}
const fileOf = (n) => FILES.find(f => f.startsWith(`${String(n).padStart(2, '0')} - `));

// ---------------------------------------------------------------- --check: every expression and Code node must compile
const CTX_NAMES = ['$', '$json', '$input', '$execution', '$workflow', '$fromAI', '$itemIndex', '$items'];
function* strings(o, trail = '') {
  if (typeof o === 'string') yield [trail, o];
  else if (Array.isArray(o)) for (const [i, v] of o.entries()) yield* strings(v, `${trail}[${i}]`);
  else if (o && typeof o === 'object') for (const [k, v] of Object.entries(o)) yield* strings(v, `${trail}.${k}`);
}
function exprSegments(value) {
  const body = value.slice(1);
  const whole = body.match(/^\s*\{\{([\s\S]*)\}\}\s*$/);
  if (whole && !whole[1].includes('}}')) return [whole[1]];
  return [...body.matchAll(/\{\{([\s\S]*?)\}\}/g)].map(m => m[1]);
}
function checkAll() {
  let n = 0, bad = 0;
  for (const f of FILES) {
    for (const node of WFS[f].wf.nodes) {
      for (const [trail, v] of strings(node.parameters)) {
        if (node.type.endsWith('.code') && trail === '.jsCode') {
          n++;
          try { new Function(...CTX_NAMES, `return (async () => { ${v} })();`); } catch (e) { bad++; console.log(`${f} [${node.name}] Code does not compile: ${e.message}`); }
        } else if (v.startsWith('=')) {
          for (const seg of exprSegments(v)) {
            n++;
            try { new Function(...CTX_NAMES, `return (${seg});`); } catch (e) { bad++; console.log(`${f} [${node.name}${trail}] expression does not parse: ${e.message}: ${seg.slice(0, 120)}`); }
          }
        }
      }
    }
  }
  console.log(`expression check: ${n} expressions/Code nodes compiled in ${FILES.length} workflows, ${bad} problem(s)`);
  process.exit(bad ? 1 : 0);
}
if (CHECK) checkAll();

// ---------------------------------------------------------------- expressions
function makeCtx(run, items, extra = {}) {
  const $ = (name) => {
    const out = run.outputs[name];
    const miss = () => { throw new Error(`expression references node "${name}" that has not run`); };
    return { isExecuted: !!out, first: () => (out ? out[0] : miss()), last: () => (out ? out[out.length - 1] : miss()), all: () => (out ?? miss()),
             get item() { return out ? (out[run.itemIndex ?? 0] ?? out[0]) : miss(); } };
  };
  return { $, $json: items[0]?.json ?? {}, $input: { all: () => items, first: () => items[0], item: items[0] },
           $execution: { id: run.execId, resumeUrl: `${API}/webhook-waiting/${run.execId}` }, $workflow: { id: run.wfId, name: run.wfName },
           $itemIndex: run.itemIndex ?? 0, $items: () => items, $fromAI: () => undefined, ...extra };
}
function evalExpr(value, run, item, extra = {}) {
  if (typeof value !== 'string' || !value.startsWith('=')) return value;
  const ctx = makeCtx(run, [item], extra);
  const one = (code) => new Function(...Object.keys(ctx), `return (${code});`)(...Object.values(ctx));
  const segs = exprSegments(value);
  const body = value.slice(1);
  const whole = body.match(/^\s*\{\{([\s\S]*)\}\}\s*$/);
  if (whole && !whole[1].includes('}}')) return one(whole[1]);
  return body.replace(/\{\{([\s\S]*?)\}\}/g, (_, code) => { const v = one(code); return v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v); });
}
function deepEval(obj, run, item, extra) {
  if (Array.isArray(obj)) return obj.map(v => deepEval(v, run, item, extra));
  if (obj && typeof obj === 'object') return Object.fromEntries(Object.entries(obj).map(([k, v]) => [k, deepEval(v, run, item, extra)]));
  return evalExpr(obj, run, item, extra);
}

// ---------------------------------------------------------------- local file server (WF-07 downloads a CSV from a URL)
const served = {};
const fileServer = CHECK ? null : http.createServer((req, res) => {
  const body = served[req.url];
  if (!body) { res.writeHead(404); res.end('no'); return; }
  res.writeHead(200, { 'Content-Type': 'text/csv' }); res.end(body);
});
let FILE_PORT = 0;

// ---------------------------------------------------------------- stubs and HTTP
const STUB_NOTES = new Set();
const stub = (what) => STUB_NOTES.add(what);
async function httpNode(node, run, item, extra = {}) {
  const p = deepEval(node.parameters, run, item, extra);
  let url = String(p.url);
  const isSlack = url.startsWith('https://slack.com/');
  const isN8n = p.nodeCredentialType === 'n8nApi';
  const forced = run.shared.opts.fail?.[node.name];
  if (forced) return { __error: true, status: forced, body: { detail: `injected failure ${forced}` } };
  if (isSlack) {
    if (run.shared.opts.failSlack) return { __error: true, status: 500, body: { detail: 'injected slack failure' } };
    const m = JSON.parse(p.jsonBody);
    if (!m.channel || !m.text) fail(`${node.name}: Slack message without channel/text`);
    if (m.blocks && (!Array.isArray(m.blocks) || m.blocks.some(b => !b.type))) fail(`${node.name}: invalid Slack blocks`);
    run.shared.sent.push({ node: node.name, to: 'slack', text: String(m.text).slice(0, 80), blocks: (m.blocks || []).length });
    stub('Slack chat.postMessage'); return { ok: true, ts: '1700000000.000100', channel: m.channel };
  }
  if (isN8n) {
    stub('n8n API (execution retry / get)');
    run.shared.n8nCalls.push(`${p.method} ${url.replace(/^https?:\/\/[^/]+/, '')}`);
    if (!/\/api\/v1\/executions\/\w+/.test(url)) fail(`${node.name}: unexpected n8n API url ${url}`);
    return p.method === 'POST' ? { id: '9001', status: 'running' } : { id: '9001', status: run.shared.opts.retryResult ?? 'success', finished: true };
  }
  const matchedBase = BUILD_APIS.find(b => url.startsWith(b));
  if (matchedBase) url = API + url.slice(matchedBase.length);
  const own = url.startsWith(API);
  if (own && p.method === 'POST' && /\/models\/[^/]+\/retrain$/.test(url)) {
    stub('POST /models/{name}/retrain (heavy training job)');
    return { job: { id: 0, model_name: url.split('/').at(-2), status: 'queued' }, stubbed: true };
  }
  const headers = {};
  if (own && p.authentication && p.authentication !== 'none') headers['X-API-Key'] = KEY;
  for (const h of p.headerParameters?.parameters ?? []) headers[h.name] = String(h.value);
  if (p.sendQuery) url += (url.includes('?') ? '&' : '?') + new URLSearchParams(p.queryParameters.parameters.map(q => [q.name, String(q.value)]));
  let body;
  if (p.sendBody && p.contentType === 'multipart-form-data') {
    body = new FormData();
    for (const prm of p.bodyParameters.parameters) {
      if (prm.parameterType === 'formBinaryData') {
        const bin = item.binary?.[prm.inputDataFieldName];
        if (!bin) { fail(`${node.name}: no binary property ${prm.inputDataFieldName}`); continue; }
        body.append(prm.name, new Blob([bin.data]), bin.fileName);
      } else body.append(prm.name, String(prm.value));
    }
  } else if (p.sendBody) {
    headers['Content-Type'] = 'application/json';
    body = p.jsonBody;
    try { JSON.parse(body); } catch { fail(`${node.name}: jsonBody is not valid JSON: ${String(body).slice(0, 200)}`); }
  }
  const r = await fetch(url, { method: p.method, headers, body });
  const wantFile = p.options?.response?.response?.responseFormat === 'file';
  if (r.ok && wantFile) {
    const buf = Buffer.from(await r.arrayBuffer());
    return { __binary: { data: { data: buf, fileName: url.split('/').pop() } }, json: { size: buf.length } };
  }
  const txt = await r.text();
  let json; try { json = JSON.parse(txt); } catch { json = { raw: txt }; }
  if (!r.ok) return { __error: true, status: r.status, body: json, url };
  if (own) run.shared.calls.push(`${p.method} ${url.replace(API, '').split('?')[0]} -> ${r.status}`);
  return json;
}
// outcome of an HTTP node honouring onError: [mainItems, errorItems]
async function httpExecute(node, run, items) {
  const list = node.executeOnce ? items.slice(0, 1) : items;
  const ok = [], err = [];
  for (let i = 0; i < list.length; i++) {
    run.itemIndex = i;
    const res = await httpNode(node, run, list[i]);
    if (res && res.__error) {
      const e = { message: `Request failed with status code ${res.status}`, httpCode: String(res.status), name: 'NodeApiError', description: JSON.stringify(res.body).slice(0, 300), node: { name: node.name } };
      if (node.onError === 'continueErrorOutput') { err.push({ json: { error: e } }); run.shared.handledErrors.push(`${node.name} -> ${res.status}`); }
      else if (node.onError === 'continueRegularOutput') ok.push({ json: { error: e, ...res.body } });
      else { fail(`${node.name}: ${node.parameters.method} -> ${res.status} ${JSON.stringify(res.body).slice(0, 200)}`); ok.push({ json: { error: e } }); }
    } else if (res && res.__binary) ok.push({ json: res.json, binary: res.__binary });
    else ok.push({ json: res });
  }
  run.itemIndex = 0;
  return [ok, err];
}

async function codeNode(node, run, items) {
  const ctx = makeCtx(run, items);
  const fn = new Function(...Object.keys(ctx), `return (async () => { ${node.parameters.jsCode} })();`);
  const out = await fn(...Object.values(ctx));
  if (!Array.isArray(out) || out.some(i => !i || typeof i.json !== 'object')) throw new Error(`${node.name}: must return [{json}]`);
  return out;
}

function ifResult(node, run, item) {
  const c = node.parameters.conditions.conditions[0];
  const left = evalExpr(c.leftValue, run, item);
  const op = c.operator.operation, right = c.rightValue;
  const res = op === 'true' ? left === true : op === 'gt' ? Number(left) > right : op === 'gte' ? Number(left) >= right
    : op === 'equals' ? left === right : (() => { throw new Error(`unsupported op ${op}`); })();
  return res ? 0 : 1;
}

// ---------------------------------------------------------------- LLM stubs (deterministic; checked against the workflow's own schema)
function parserSchema(wf, agentName) {
  for (const [src, kinds] of Object.entries(wf.connections)) {
    for (const outs of kinds.ai_outputParser ?? []) for (const c of outs) {
      if (c.node === agentName) return JSON.parse(wf.nodes.find(n => n.name === src).parameters.inputSchema);
    }
  }
  return null;
}
function checkSchema(out, schema, who) {
  for (const k of schema.required ?? []) if (out[k] === undefined) fail(`${who}: structured output misses required "${k}"`);
  for (const [k, def] of Object.entries(schema.properties ?? {})) {
    if (out[k] !== undefined && def.enum && !def.enum.includes(out[k])) fail(`${who}: "${k}"=${out[k]} not in ${def.enum}`);
  }
}
const GOOD_SQL = "SELECT market, round(sum(revenue),2) AS revenue FROM sales WHERE invoice_date >= '2011-01-01' AND invoice_date < '2012-01-01' GROUP BY 1 ORDER BY 2 DESC";
function agentStub(node, run, text) {
  const role = node.name.replace(' (Gemini fallback)', '');
  const llm = run.shared.opts.llm ?? {};
  const prompt = (() => { try { return JSON.parse(text); } catch { return {}; } })();
  switch (role) {
    case 'Intent Router': return { route: llm.route ?? 'historical_sql', ml_tool: llm.ml_tool ?? 'forecast', whatif: { demand_change_pct: -10, discount_pct: 5, horizon_days: 14 }, rationale: 'stub' };
    case 'SQL Writer': return { sql: (prompt.attempt ?? 1) < (llm.sqlGoodAt ?? 2) ? 'SELECT market, sum(revenu) FROM sales GROUP BY 1' : GOOD_SQL, rationale: 'stub' };
    case 'Data Analyst': return { findings: [{ statement: 'Stub finding from the evidence', evidence: 'evidence.rows' }], key_numbers: [{ label: 'rows', value: '3' }], caveats: ['stub caveat'] };
    case 'Business Critic': return (llm.criticRevise && (prompt.evidence ? true : true) && !run.shared.criticRevised) ? (run.shared.criticRevised = true, { verdict: 'revise', unsupported_claims: ['stub unsupported claim'], missing_caveats: [], feedback: 'cite the evidence' })
      : { verdict: 'pass', unsupported_claims: [], missing_caveats: [], feedback: 'ok' };
    case 'Decision Advisor': return { answer: 'Stub answer based on the verified findings.', recommendation: 'Review the top segment.', confidence: 'medium', actions: [{ action: 'Review', owner: 'manager', risk: 'low', requires_approval: true }] };
    default: throw new Error('no agent stub for ' + node.name);
  }
}

// ---------------------------------------------------------------- engine
let EXEC = 0;
function newRun(wf, shared) {
  return { wf, wfId: wf.id, wfName: wf.name, execId: `dry-${++EXEC}`, outputs: {}, order: [], mergeBuf: {}, response: null, itemIndex: 0, steps: 0, shared, lastItems: [] };
}
function newShared(opts = {}) { return { opts, calls: [], sent: [], n8nCalls: [], handledErrors: [], subCalls: [], resumed: [], agents: [] }; }

async function runChild(targetId, items, parent, wait) {
  const file = BY_ID[targetId];
  if (!file) { fail(`Execute Workflow: no workflow with id ${targetId}`); return items; }
  const { wf, byName } = WFS[file];
  const trig = wf.nodes.find(n => n.type.endsWith('executeWorkflowTrigger'));
  if (!trig) { fail(`${file}: has no Execute Workflow Trigger but is called as a sub-workflow`); return items; }
  parent.shared.subCalls.push(`${parent.wfName.slice(0, 5)} -> ${wf.name.slice(0, 5)}${wait ? '' : ' (no wait)'}`);
  const run = newRun(wf, parent.shared);
  await start(wf, byName, run, trig.name, items);
  return wait ? run.lastItems : items;
}

async function execute(name, items, ctx, inputIndex = 0) {
  const { byName, wf, run } = ctx;
  const node = byName[name];
  if (!node) throw new Error(`connection to unknown node ${name}`);
  if (++run.steps > 4000) throw new Error('runaway loop (more than 4000 node executions)');
  const t = node.type.split('.').pop();
  const opts = run.shared.opts;
  let outputs = [[]];
  if (t === 'merge') {
    run.mergeBuf[name] = run.mergeBuf[name] || {};
    run.mergeBuf[name][inputIndex] = items;
    if (Object.keys(run.mergeBuf[name]).length < 2) return;
    outputs = [[...run.mergeBuf[name][0], ...run.mergeBuf[name][1]]];
  } else if (t === 'code') {
    outputs = [await codeNode(node, run, items)];
  } else if (t === 'httpRequest') {
    outputs = await httpExecute(node, run, items);
  } else if (t === 'if') {
    outputs = [[], []];
    for (const it of items) outputs[ifResult(node, run, it)].push(it);
  } else if (t === 'switch') {
    const rules = node.parameters.rules.values;
    outputs = rules.map(() => []).concat([[]]);
    for (const it of items) {
      const k = rules.findIndex(r => { const c = r.conditions.conditions[0]; return evalExpr(c.leftValue, run, it) === c.rightValue; });
      outputs[k === -1 ? rules.length : k].push(it);
    }
  } else if (t === 'splitOut') {
    outputs = [items.flatMap(it => (it.json[node.parameters.fieldToSplitOut] || []).map(x => ({ json: x })))];
  } else if (t === 'set') {
    outputs = [items.map(it => ({ json: JSON.parse(evalExpr(node.parameters.jsonOutput, run, it)) }))];
  } else if (t === 'chainLlm' || t === 'agent') {
    stub(t === 'agent' ? 'LLM agents (Groq/Gemini)' : 'LLM chains (Groq/Gemini)');
    const res = [];
    for (const it of items) {
      const text = evalExpr(node.parameters.text, run, it);
      if ((opts.failLlm ?? []).includes(name)) {
        if (node.onError === 'continueErrorOutput') { outputs = [[], [{ json: { error: { message: 'LLM provider unavailable (injected)', name: 'NodeOperationError' } } }]]; run.shared.handledErrors.push(`${name} -> LLM error`); res.length = 0; break; }
        res.push({ json: { error: { message: 'LLM unavailable (injected)' } } }); continue;
      }
      run.shared.agents.push(name);
      if (t === 'chainLlm') res.push({ json: { text: '• (stub LLM text)' } });
      else if (ctx.agent) res.push(...await ctx.agent(node, run, [it]));
      else {
        const out = agentStub(node, run, text);
        const schema = parserSchema(wf, name) ?? parserSchema(wf, name.replace(' (Gemini fallback)', ''));
        if (!schema) fail(`${name}: agent has no structured output parser`);
        else checkSchema(out, schema, name);
        res.push({ json: { output: out } });
      }
    }
    if (outputs.flat().length === 0 && outputs.length === 1) outputs = node.onError === 'continueErrorOutput' ? [res, []] : [res];
    else if (outputs[1]?.length && !res.length) { /* error branch */ }
  } else if (t === 'respondToWebhook') {
    run.response = JSON.parse(evalExpr(node.parameters.responseBody, run, items[0]));
    run.responseCode = node.parameters.options?.responseCode ?? 200;
    outputs = [items];
  } else if (t === 'gmail') {
    const p = deepEval(node.parameters, run, items[0]);
    if (!p.sendTo || !p.subject || !String(p.message).includes('<')) fail(`${name}: bad e-mail`);
    run.shared.sent.push({ node: name, to: 'gmail', subject: String(p.subject).slice(0, 60) });
    stub('Gmail send'); outputs = [[{ json: { id: 'msg-1', labelIds: ['SENT'] } }]];
  } else if (t === 'wait') {
    if (node.parameters.resume === 'webhook') {
      const r = run.shared.opts.resume;
      const body = typeof r === 'function' ? r(run) : (r ?? { decision: 'approve', approver: 'dryrun_manager', comment: 'dry run' });
      if (node.parameters.authentication !== 'headerAuth') fail(`${name}: resume webhook is not authenticated`);
      run.shared.resumed.push(`${name}:${body.decision ?? 'timeout'}`);
      outputs = [[{ json: { headers: {}, params: {}, query: {}, body } }]];
    } else outputs = [items];            // time interval: no sleeping in a dry run
  } else if (t === 'executeWorkflow') {
    const wait = node.parameters.options?.waitForSubWorkflow !== false;
    outputs = [await runChild(node.parameters.workflowId.value, items, run, wait)];
  } else if (t === 'splitInBatches') {
    const loopStart = wf.connections[name].main[1].map(c => c.node);
    const done = [];
    for (const it of items) {
      run.outputs[name] = [it];
      run.loopReturn = null;
      for (const n of loopStart) await execute(n, [it], { ...ctx, loopNode: name });
      if (run.loopReturn) done.push(...run.loopReturn);
    }
    run.outputs[name] = items;
    for (const c of wf.connections[name].main[0]) await execute(c.node, done, ctx, c.index);
    return;
  } else {
    throw new Error(`no executor for ${node.type}`);
  }
  run.outputs[name] = outputs.find(o => o.length) ?? [];
  run.order.push(name);
  if (outputs.some(o => o.length)) run.lastItems = outputs.find(o => o.length);
  const conns = wf.connections[name]?.main ?? [];
  for (let o = 0; o < conns.length; o++) {
    if (!outputs[o]?.length) continue;
    for (const c of conns[o]) {
      if (c.node === ctx.loopNode) { run.loopReturn = outputs[o]; continue; }
      await execute(c.node, outputs[o], ctx, c.index);
    }
  }
}

async function start(wf, byName, run, startName, items, agent) {
  run.outputs[startName] = items;
  run.order.push(startName);
  run.lastItems = items;
  for (const c of wf.connections[startName]?.main?.[0] ?? []) await execute(c.node, items, { wf, byName, run, agent }, c.index);
}

// one top-level test: returns the run (or throws inside n8n semantics -> counted as a workflow error)
const RESULTS = [];
async function test(n, label, startName, startItems, opts = {}, check = () => {}, agent) {
  if (process.env.ONLY && !process.env.ONLY.split(',').includes(String(n))) return null;
  const file = fileOf(n);
  const { wf, byName } = WFS[file];
  const shared = newShared(opts);
  const run = newRun(wf, shared);
  const before = failures;
  let threw = null;
  try { await start(wf, byName, run, startName, startItems, agent); } catch (e) { threw = e.message; }
  if (threw && !opts.expectThrow) fail(`workflow raised: ${threw}`);
  if (!threw && opts.expectThrow) fail('expected the workflow to raise');
  try { await check(run, shared); } catch (e) { fail(`${label}: check raised ${e.message}`); }
  const u = (a) => [...new Set(a)].length;
  RESULTS.push({ wf: n, label, ok: failures === before, nodes: u(run.order), api: shared.calls.length, handled: shared.handledErrors.length, subs: shared.subCalls.length,
                 sent: shared.sent.length, threw });
  if (process.env.TRACE) log("   order:", run.order.join(" > "));
  log(`  ${failures === before ? 'ok  ' : 'FAIL'} ${label}: ${u(run.order)} nodes, ${shared.calls.length} real API calls` +
      (shared.subCalls.length ? `, sub-workflows ${[...new Set(shared.subCalls)].join(' ')}` : '') +
      (shared.handledErrors.length ? `, handled errors ${shared.handledErrors.join('; ')}` : '') + (shared.resumed.length ? `, resumed ${shared.resumed.join(',')}` : ''));
  return run;
}
const body = (b) => [{ json: { body: b, headers: {} } }];
const callsHave = (shared, pat) => shared.calls.some(c => c.includes(pat));
const need = (cond, msg) => { if (!cond) fail(msg); };

// ---------------------------------------------------------------- setup helpers (real API calls, like an operator would make)
async function api(method, p, b, headers = {}) {
  const r = await fetch(API + p, { method, headers: { 'X-API-Key': KEY, 'Content-Type': 'application/json', ...headers }, body: b ? JSON.stringify(b) : undefined });
  const j = await r.json().catch(() => ({}));
  return { status: r.status, json: j };
}
const uniq = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
async function freshIncident(tag = 'dry') {
  const inc = await api('POST', '/incidents', { incident_type: 'revenue_drop', title: `dry run ${tag} ${uniq()}`, severity: 'low', dedup_key: `dry|${tag}|${uniq()}` });
  const id = inc.json.incident.incident_id;
  const gen = await api('POST', `/incidents/${id}/strategies/generate`);
  return { incident_id: id, strategy_id: gen.json.items[0].strategy_id };
}

// ---------------------------------------------------------------- scripted agent for WF-01: calls the workflow's OWN tool nodes
function wf01Agent(byName) {
  return async (node, run) => {
    const call = async (toolName, fromAI) => {
      const t = byName[toolName];
      const extra = { $fromAI: (k) => fromAI[k] };
      const p = deepEval(t.parameters, run, { json: {} }, extra);
      if (!p.toolDescription) fail(`${toolName}: no description`);
      const res = await httpNode(t, run, { json: {} }, extra);
      return res && res.__error ? { error: res.status, detail: res.body } : res;
    };
    const schema = await call('get_schema', {});
    if (!schema.schema_text) fail('get_schema returned no schema_text');
    const bad = await call('run_sql', { sql: 'SELECT market, sum(revenu) FROM sales GROUP BY 1' });
    if (bad.ok !== false) fail('broken SQL should return ok=false for retry');
    const good = await call('run_sql', { sql: GOOD_SQL });
    if (!good.ok) fail('run_sql failed: ' + JSON.stringify(good).slice(0, 200));
    for (const [tn, args] of [['search_docs', { query: 'cancellation rate' }], ['forecast', { target: 'revenue', horizon_days: 14 }], ['churn_risk', { top_n: 3 }],
                              ['anomalies', { days: 30 }], ['explain_customer', { customer_id: '12347' }],
                              ['what_if', { horizon_days: 14, demand_change_pct: -10, discount_pct: 5 }], ['revenue_leakage', { days: 90 }],
                              ['root_cause', { metric: 'revenue' }], ['business_risks', {}]]) {
      const r = await call(tn, args);
      if (r.error || r.detail) fail(`${tn}: ${JSON.stringify(r).slice(0, 160)}`);
      if (tn === 'what_if' && r.simulated !== true) fail('what_if result must be labelled simulated');
    }
    return [{ json: { output: 'United Kingdom leads 2011 revenue with GBP 8,019,210.82.\nData period: 2011-01-01 to 2011-12-31',
                      intermediateSteps: [{ action: { tool: 'get_schema' } }, { action: { tool: 'run_sql' } }] } }];
  };
}

function csv(rows) {
  return ['Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country', ...rows].join('\n') + '\n';
}
const inv = () => String(500000 + Math.floor(Math.random() * 400000));

// ---------------------------------------------------------------- the tests
async function ensureUsers() {      // real app users the approval rules need: the service key is judged by the forwarded user's DB role
  for (const [username, role] of [['dryrun_manager', 'manager'], ['dryrun_requester', 'manager']]) {
    const r = await api('POST', '/users', { username, display_name: username, role, password: `dryrun-${username}-pass-123` });
    if (![201, 409].includes(r.status)) { fail(`cannot ensure user ${username}: ${r.status}`); }
  }
}

async function main() {
  await ensureUsers();
  log(`API ${API}`);
  const health = await (await fetch(`${API}/health`)).json();
  log('health', JSON.stringify(health));
  await new Promise(r => fileServer.listen(0, '127.0.0.1', r));
  FILE_PORT = fileServer.address().port;
  const fileUrl = (name, content) => { served['/' + name] = content; return `http://127.0.0.1:${FILE_PORT}/${name}`; };
  const t0 = Date.now();

  log('\nWF-01 Analyst Agent');
  for (const [label, question, blocked] of [['allowed question (agent tools via the workflow nodes)', 'Revenue by market in 2011?', false], ['write attempt is blocked before any LLM', 'Delete all orders from 2010', true]]) {
    const agent = wf01Agent(WFS[fileOf(1)].byName);
    await test(1, label, 'Chat Webhook', body({ question, user_id: 'dryrun', session_id: 'dry:s1', request_id: `dry_${uniq()}`, channel: 'n8n' }), {}, (run, sh) => {
      const r = run.response;
      need(!!r, 'no webhook response');
      if (blocked) { need(r.status === 'blocked', 'expected blocked'); need(sh.agents.length === 0, 'LLM agent ran for a blocked question'); }
      else need(r.status === 'ok' && r.row_count === 3 && r.sql_attempts.failed === 1, `expected ok with 3 rows and 1 failed attempt, got ${JSON.stringify(r).slice(0, 160)}`);
    }, agent);
  }
  await test(1, 'primary agent fails -> Gemini fallback answers', 'Chat Webhook', body({ question: 'Revenue by market in 2011?', request_id: `dry_${uniq()}` }),
    { failLlm: ['Analyst Agent'] }, (run, sh) => { need(sh.agents.includes('Analyst Agent (Gemini fallback)'), 'fallback agent did not run'); need(run.response?.status === 'ok', 'no ok answer via fallback'); },
    wf01Agent(WFS[fileOf(1)].byName));

  log('\nWF-02 Slack bot');
  await test(2, 'mention -> /chat -> threaded reply', 'Slack Mention', [{ json: { type: 'app_mention', text: '<@U0BOT> delete all customers', user: 'U123', channel: 'C999', ts: '1733300000.000200', event_ts: '1733300000.000200', team: 'T1' } }],
    {}, (run, sh) => { need(sh.sent.length === 1, 'no Slack reply'); });

  log('\nWF-03 Weekly digest');
  await test(3, 'digest with anomalies, forecast, actions, Slack + Gmail', 'Run Now', [{ json: {} }], {}, (run, sh) => {
    need(sh.sent.length === 2, 'expected Slack + Gmail');
    need(callsHave(sh, 'PATCH /reports/'), 'delivery not recorded');
    for (const c of ['GET /anomalies', 'POST /predict/forecast', 'GET /executive/summary']) need(callsHave(sh, c), `digest did not call ${c}`);
    need(JSON.stringify(run.outputs['Compose Digest'][0].json.blocks).includes('Recommended actions'), 'digest has no recommended actions section');
  });
  await test(3, 'Groq fails -> Gemini fallback summary', 'Run Now', [{ json: {} }], { failLlm: ['Write Summary'] }, (run, sh) => need(sh.agents.includes('Write Summary (Gemini fallback)'), 'fallback chain did not run'));

  log('\nWF-04 Anomaly alerts');
  await test(4, 'test anomaly -> Slack alert', 'Simulate Anomaly (test)', [{ json: {} }], {}, (run, sh) => need(sh.sent.length > 0, 'test anomaly produced no alert'));
  await test(4, 'second run sends nothing (alert_key dedup)', 'Test Run', [{ json: { started: Date.now(), body: { test_scenario: 'drop' } } }], {}, (run, sh) => need(sh.sent.length === 0, 'dedup failed: alerts sent twice'));

  log('\nWF-05 ML tools and model ops');
  for (const b of [{ action: 'forecast', horizon: 7 }, { action: 'forecast', horizon_days: 14 }, { action: 'churn', top_n: 2 }, { action: 'explain', customer_id: 12347 }, { action: 'anomalies', days: 60 },
                   { action: 'versions', model: 'churn' }, { action: 'drift', model: 'churn' }, { action: 'health' }]) {
    await test(5, `action ${b.action}${b.horizon ? ' ' + b.horizon + 'd' : ''}`, 'ML Webhook', body(b), {}, (run) => { const r = run.response || {}; need(!r.error && !r.detail && Object.keys(r).length > 0, `bad response ${JSON.stringify(r).slice(0, 160)}`); });
  }
  await test(5, 'promote without confirm is refused by the gate', 'ML Webhook', body({ action: 'promote', model: 'churn', version: 1 }), {}, (run, sh) => { need(run.response?.error === 'gate_refused', 'gate did not refuse'); need(!callsHave(sh, '/promote'), 'promote was called'); });
  await test(5, 'rollback without approver is refused', 'ML Webhook', body({ action: 'rollback', model: 'churn', confirm: true }), {}, (run) => need(run.response?.error === 'gate_refused', 'gate did not refuse'));
  await test(5, 'confirmed promote of a missing version is a handled API error', 'ML Webhook', body({ action: 'promote', model: 'churn', version: 999, confirm: true, approver: 'dry-admin' }), {},
    (run, sh) => { need(sh.handledErrors.some(h => h.startsWith('Promote or Rollback')), 'API rejection not handled'); need(callsHave(sh, 'POST /errors/report'), 'error not reported'); });
  await test(5, 'unknown action', 'ML Webhook', body({ action: 'nope' }), {}, (run) => need(run.response?.error === 'unknown action', 'no unknown-action answer'));
  await test(5, 'weekly retraining (training itself stubbed), drift refresh, report', 'Sunday 02:00', [{ json: {} }], {}, (run, sh) => { need(callsHave(sh, 'GET /models'), 'models not listed'); need(sh.sent.length === 1, 'no Slack report'); });

  log('\nWF-06 Test suite');
  await test(6, '20 cases scored (locally no LLM key: answers fail by design)', 'Run Test Suite', [{ json: {} }], {}, (run) => { const s = run.outputs['Summarise']?.[0]?.json; need(s?.total === 20, `expected 20 scored cases, got ${s?.total}`); });

  log('\nWF-07 Smart data pipeline');
  const clean = csv([`${inv()},85123A,WHITE HANGING HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom`, `${inv()},71053,WHITE METAL LANTERN,8,2011-06-01 10:05:00,3.39,17850,United Kingdom`]);
  const dirty = csv([`${inv()},85123A,WHITE HANGING HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom`, `${inv()},71053,LANTERN,0,2011-06-01 10:05:00,3.39,17850,United Kingdom`, `${inv()},22752,SET OF 4,3,2011-06-02 09:00:00,-1,17851,Germany`]);
  const cleanUrl = fileUrl('clean.csv', clean);
  await test(7, 'clean file -> staged -> auto-approved', 'Ingest Webhook', body({ file_url: cleanUrl, source_name: 'dry run clean ' + uniq(), filename: 'clean.csv' }), {}, (run, sh) => {
    need(run.response?.status === 'awaiting_approval', `intake status ${run.response?.status}`); need(run.outputs['Approve Batch']?.[0]?.json.status === 'approved', 'batch not approved'); need(sh.resumed.length === 0, 'asked a human for a clean batch'); });
  await test(7, 'file with bad rows -> reviewer decision (Wait + webhook) -> approved', 'Ingest Webhook', body({ file_url: fileUrl('dirty.csv', dirty), source_name: 'dry run dirty ' + uniq() }), {}, (run, sh) => {
    need(sh.resumed.length === 1, 'reviewer was not asked'); need(run.outputs['Assess Batch'][0].json.rejected > 0, 'bad rows not quarantined'); need(run.outputs['Approve Batch']?.[0]?.json.status === 'approved', 'batch not approved after the decision'); });
  await test(7, 'rejected by the reviewer', 'Ingest Webhook', body({ file_url: fileUrl('dirty2.csv', csv([`${inv()},85123A,X,6,2011-06-01 10:00:00,2.55,17850,United Kingdom`, `${inv()},71053,Y,0,2011-06-01 10:05:00,3.39,17850,France`])), source_name: 'dry run reject ' + uniq() }),
    { resume: { decision: 'reject', approver: 'dryrun_manager' } }, (run) => need(run.outputs['Reject Batch']?.[0]?.json.status === 'rejected', 'batch not rejected'));
  await test(7, 'same file again is an idempotent replay (skipped)', 'Ingest Webhook', body({ file_url: cleanUrl, source_name: 'dry run clean replay' }), {}, (run) => need(!!run.response, 'no response'));
  await test(7, 'stale batch reminder (schedule)', 'Every 6 hours', [{ json: {} }], {}, (run, sh) => need(callsHave(sh, 'GET /data/batches'), 'batches not listed'));

  log('\nWF-08 Multi-agent decision engine');
  const ask = (q) => body({ question: q, user_id: 'dryrun', request_id: `dry_${uniq()}` });
  const respOk = (route) => (run, sh) => { const r = run.response; need(r && r.status !== undefined, 'no response'); need(r?.decision?.route === route, `route ${r?.decision?.route} != ${route}`);
    for (const a of ['Intent Router', 'Data Analyst', 'Business Critic', 'Decision Advisor']) need(sh.agents.includes(a), `${a} did not run`); };
  await test(8, 'historical SQL: first SQL rejected by the guard, 2nd attempt accepted', 'Decision Webhook', ask('Revenue by market in 2011?'), { llm: { route: 'historical_sql' } }, (run, sh) => {
    respOk('historical_sql')(run, sh); need(sh.agents.filter(a => a === 'SQL Writer').length === 2, 'SQL Writer should run twice (bounded retry)'); need(callsHave(sh, 'POST /query'), 'guarded /query not used'); });
  await test(8, 'three rejected attempts stop the SQL loop (bounded at 3)', 'Decision Webhook', ask('Revenue by market in 2011?'), { llm: { route: 'historical_sql', sqlGoodAt: 99 } }, (run, sh) => {
    need(sh.agents.filter(a => a === 'SQL Writer').length === 3, 'retries must be bounded at 3'); });
  await test(8, 'ML route (forecast)', 'Decision Webhook', ask('What will revenue be next month?'), { llm: { route: 'ml', ml_tool: 'forecast' } }, (run, sh) => { respOk('ml')(run, sh); need(callsHave(sh, 'POST /predict/forecast'), 'forecast not called'); });
  await test(8, 'RAG route', 'Decision Webhook', ask('What is the cancellation rate?'), { llm: { route: 'rag' } }, (run, sh) => { respOk('rag')(run, sh); need(callsHave(sh, 'POST /agent/docs/search'), 'docs not searched'); });
  await test(8, 'what-if route', 'Decision Webhook', ask('What if we cut prices 5% and demand falls 10%?'), { llm: { route: 'what_if' } }, (run, sh) => { respOk('what_if')(run, sh); need(callsHave(sh, 'POST /whatif/simulate'), 'simulator not called'); });
  await test(8, 'combined route (SQL + forecast), critic asks for one revision', 'Decision Webhook', ask('How did 2011 go and what comes next?'), { llm: { route: 'combined', criticRevise: true } }, (run, sh) => {
    respOk('combined')(run, sh); need(callsHave(sh, 'POST /predict/forecast') && callsHave(sh, 'POST /query'), 'combined needs SQL and forecast'); need(sh.agents.filter(a => a === 'Data Analyst').length === 2, 'critic revision round missing'); });
  await test(8, 'write attempt blocked by the deterministic precheck (no agent runs)', 'Decision Webhook', ask('Delete all orders from 2010'), {}, (run, sh) => { need(run.response?.status === 'blocked', 'not blocked'); need(sh.agents.length === 0, 'an LLM agent ran'); });
  await test(8, 'Groq router fails -> Gemini fallback agent', 'Decision Webhook', ask('Revenue by market in 2011?'), { llm: { route: 'rag' }, failLlm: ['Intent Router'] }, (run, sh) => need(sh.agents.includes('Intent Router (Gemini fallback)'), 'router fallback missing'));

  log('\nWF-09 Revenue leakage');
  await test(9, 'leakage scan -> incident -> WF-17 -> WF-16 (approval resumed, executed)', 'Run Now', [{ json: {} }], {}, (run, sh) => { need(callsHave(sh, 'GET /leakage'), 'leakage not read'); need(callsHave(sh, 'POST /incidents'), 'no incident'); });
  log('\nWF-10 Churn prevention');
  await test(10, 'weekly churn run -> Slack -> WF-16', 'Run Now', [{ json: {} }], {}, (run, sh) => { need(callsHave(sh, 'POST /churn-prevention/run'), 'churn run missing'); need(sh.sent.length >= 1, 'no Slack summary'); });
  log('\nWF-11 Demand forecasting');
  await test(11, '7/30/90-day forecasts vs actuals', 'Run Now', [{ json: {} }], {}, (run, sh) => { need(sh.calls.filter(c => c.startsWith('POST /predict/forecast')).length === 3, 'expected 3 forecasts'); need(callsHave(sh, 'GET /models/health'), 'model health missing');
    need(run.outputs['Compare'][0].json.rows.every(r => r.trailing_actual !== null), 'actuals missing'); });
  log('\nWF-12 What-if simulator');
  await test(12, 'webhook scenario', 'What-If Webhook', body({ demand_change_pct: -15, discount_pct: 10, horizon_days: 21, market_change_pct: { Europe: -5 } }), {}, (run) => { const r = run.response; need(r?.simulated === true, 'not labelled simulated'); need(r?.scenario_total !== undefined, 'no scenario'); });
  await test(12, 'manual example + Groq failure -> Gemini fallback', 'Example Scenario (-10% demand)', [{ json: {} }], { failLlm: ['Explain Scenario'] }, (run, sh) => need(sh.agents.includes('Explain Scenario (Gemini fallback)'), 'fallback missing'));
  await test(12, 'out-of-range input is clamped, not forwarded', 'What-If Webhook', body({ demand_change_pct: 9999, discount_pct: -4 }), {}, (run) => need(run.response?.inputs?.demand_change_pct === 200, 'input not clamped'));
  log('\nWF-13 Dynamic pricing advisor');
  await test(13, 'recommendations -> approval requests -> WF-16', 'Run Now', [{ json: {} }], {}, (run, sh) => { need(callsHave(sh, 'GET /pricing/recommendations'), 'no recommendations'); need(sh.sent.length >= 1, 'no advice posted'); });
  log('\nWF-14 Business risk radar');
  await test(14, 'refresh + heatmap + alerts', 'Run Now', [{ json: {} }], {}, (run, sh) => { for (const c of ['POST /risks/refresh', 'GET /risks', 'GET /risks/heatmap']) need(callsHave(sh, c), `${c} missing`); });
  log('\nWF-15 Root cause investigation');
  await test(15, 'webhook: last 30 days vs previous', 'Root Cause Webhook', body({ metric: 'revenue' }), {}, (run) => { const r = run.response; need(r?.confirmed?.length > 0, 'no confirmed drivers'); need(r?.all_reconcile === true, 'decomposition does not reconcile'); });
  const f15 = await freshIncident('wf15');
  await test(15, 'sub-workflow call with a linked incident', 'Called by Another Workflow', [{ json: { incident_id: f15.incident_id } }], {}, (run, sh) => need(callsHave(sh, `GET /incidents/${f15.incident_id}`), 'incident not read'));
  await test(15, 'daily anomaly follow-up', 'Daily 08:15 anomaly follow-up', [{ json: {} }], {}, (run, sh) => need(callsHave(sh, 'GET /anomalies'), 'anomalies not read'));
  log('\nWF-16 Decision approval engine');
  let f = await freshIncident('wf16a');
  await test(16, 'approve: request -> reviewers -> resume -> decide -> verify -> execute', 'Approval Request Webhook', body(f), {}, (run, sh) => {
    need(run.outputs['Summarise Outcome'][0].json.status === 'approved', 'not approved'); need(callsHave(sh, 'POST /executions'), 'no execution'); need(sh.sent.length >= 2, 'reviewers not notified'); });
  f = await freshIncident('wf16b');
  await test(16, 'reject: nothing executed', 'Called by Another Workflow', [{ json: f }], { resume: { decision: 'reject', approver: 'dryrun_manager', comment: 'not now' } }, (run, sh) => { need(run.outputs['Summarise Outcome'][0].json.status === 'rejected', 'not rejected'); need(!callsHave(sh, 'POST /executions'), 'executed a rejected request'); });
  f = await freshIncident('wf16c');
  await test(16, 'no decision before the deadline -> escalate', 'Called by Another Workflow', [{ json: f }], { resume: {} }, (run, sh) => { need(callsHave(sh, '/transition'), 'incident not escalated'); need(!callsHave(sh, 'POST /executions'), 'executed without approval'); });
  need((await api('GET', `/incidents/${f.incident_id}`)).json.status === 'escalated', 'incident status is not escalated');
  f = await freshIncident('wf16d');
  // the approval is requested by a REAL user, so deciding it as that same user must be refused by the server (self-approval)
  const reqd = await api('POST', '/approvals', { incident_id: f.incident_id, strategy_id: f.strategy_id, idempotency_key: `dry-self-${uniq()}`, deadline_hours: 48 }, { 'X-User-Id': 'dryrun_requester' });
  need(reqd.status === 201 && reqd.json.approval.requested_by === 'dryrun_requester', 'self-approval fixture not created');
  const fSelf = { approval_id: reqd.json.approval.approval_id };
  await test(16, 'requester cannot approve own request (server rule surfaced)', 'Called by Another Workflow', [{ json: fSelf }], { resume: { decision: 'approve', approver: 'dryrun_requester' } }, (run, sh) => { need(sh.handledErrors.some(h => h.startsWith('Record Decision')), 'self-approval was not refused'); need(!callsHave(sh, 'POST /executions'), 'executed'); });
  log('\nWF-17 Recovery strategy optimizer');
  const f17 = await freshIncident('wf17');
  await test(17, 'sub-workflow: ranked strategies with weights', 'Called by Another Workflow', [{ json: { incident_id: f17.incident_id } }], {}, (run) => { const r = run.lastItems[0].json; need(r.ranking.length >= 2 && r.weights, 'no ranking'); need(r.ranking[0].score >= r.ranking[1].score, 'not sorted by score'); });
  await test(17, 'webhook without incident_id raises (-> WF-19)', 'Strategy Webhook', body({}), { expectThrow: true }, () => {});
  log('\nWF-18 Closed-loop automation');
  await test(18, 'replay (manual): historical cut-off, simulated outcome', 'Replay Simulation (manual)', [{ json: {} }], {}, (run, sh) => { need(callsHave(sh, 'POST /closed-loop/run'), 'closed loop not run'); need(run.outputs['Summarise Replay'][0].json.simulated === true, 'replay not labelled simulated'); });
  const f18 = await freshIncident('wf18');
  await test(18, 'live: WF-15 -> WF-17 -> WF-16 -> outcomes', 'Closed Loop Webhook', body({ mode: 'live', incident_id: f18.incident_id }), {}, (run, sh) => {
    for (const s of ['WF-18 -> WF-15', 'WF-18 -> WF-17', 'WF-18 -> WF-16']) need(sh.subCalls.some(c => c.startsWith(s)), `${s} missing`); need(run.outputs['Summarise Live'][0].json.status === 'approved', 'not approved'); });
  await test(18, 'live, scheduled: next detected incident (or nothing to do)', 'Every Wednesday 09:00', [{ json: { timestamp: new Date().toISOString() } }], {}, (run, sh) => need(sh.sent.length === 1, 'no summary'));
  log('\nWF-19 Self-healing pipeline (error workflow)');
  const errPayload = (wfName, msg, node = 'Forecast') => [{ json: { execution: { id: String(4000 + Math.floor(Math.random() * 999)), url: 'http://n8n.local/execution/1', error: { message: msg, name: 'NodeApiError' }, lastNodeExecuted: node, mode: 'trigger' }, workflow: { id: 'abc123', name: wfName } } }];
  await test(19, 'timeout (504) -> retryable -> retried -> recovered', 'Error Trigger', errPayload('WF-11 Demand Forecasting', 'The service was not able to process your request: gateway timeout (504)'), {}, (run, sh) => {
    need(sh.n8nCalls.some(c => c.startsWith('POST') && c.endsWith('/retry')), 'execution not retried'); need(run.order.includes('Audit Recovered'), 'not audited as recovered'); need(callsHave(sh, 'POST /errors/report'), 'not classified by the API'); });
  await test(19, 'retry fails -> dead letter -> Slack escalation + audit', 'Error Trigger', errPayload('WF-14 Business Risk Radar', 'Request timed out (504) after 60000 ms'), { retryResult: 'error' }, (run) => { need(run.order.includes('Dead Letter') && run.order.includes('Audit Escalated'), 'not escalated'); });
  await test(19, 'authentication error (401) is never retried', 'Error Trigger', errPayload('WF-09 Revenue Leakage Detection', 'Request failed with status code 401: invalid api key', 'Get Leakage'), {}, (run, sh) => { need(sh.n8nCalls.length === 0, 'a non-retryable error was retried'); need(run.order.includes('Dead Letter'), 'no dead letter'); });
  await test(19, 'WF-16 failures are never auto-retried (business side effects)', 'Error Trigger', errPayload('WF-16 Decision Approval Engine', 'timeout (504)', 'Execute Action'), {}, (run, sh) => { need(sh.n8nCalls.length === 0, 'WF-16 was retried'); need(run.outputs['Retry Eligibility'][0].json.reason.includes('side effects'), 'reason missing'); });
  await test(19, 'Slack down -> Gmail fallback', 'Error Trigger', errPayload('WF-09 Revenue Leakage Detection', 'Request failed with status code 401', 'Get Leakage'), { failSlack: true }, (run, sh) => need(sh.sent.some(s => s.to === 'gmail'), 'no Gmail fallback'));
  await test(19, 'classification API down -> local classification still handles the error', 'Error Trigger', errPayload('WF-11 Demand Forecasting', 'connection refused'), { fail: { 'Classify (API)': 503 } }, (run) => need(run.order.includes('Local Classification'), 'no local classification'));
  log('\nWF-20 Executive intelligence agent');
  await test(20, 'scheduled briefing: Slack + Gmail', 'Weekdays 07:30', [{ json: { timestamp: 'x' } }], {}, (run, sh) => { for (const c of ['GET /executive/summary', 'GET /models/health', 'GET /health/services', 'GET /reliability/metrics']) need(callsHave(sh, c), `${c} missing`); need(sh.sent.length === 2, 'expected Slack + Gmail'); });
  await test(20, 'webhook briefing; Groq down -> Gemini fallback', 'Executive Webhook', body({}), { failLlm: ['Write Briefing'] }, (run, sh) => { need(!!run.response?.briefing, 'no briefing'); need(sh.agents.includes('Write Briefing (Gemini fallback)'), 'fallback missing'); });

  // ---- handled-error branches: force one API node of every workflow to fail and require /errors/report
  log('\nError branches (a forced 503 on one API node per workflow must reach POST /errors/report and the automation log)');
  const fx = await freshIncident('errbranch');
  const ERR = [[1, 'Chat Webhook', body({ question: 'Revenue by market?', request_id: `dry_${uniq()}` }), 'Safety Precheck', true], [2, 'Slack Mention', [{ json: { text: 'hi there', user: 'U1', channel: 'C1', ts: '1733300001.000200', team: 'T1' } }], 'Ask InsightFlow'],
    [3, 'Run Now', [{ json: {} }], 'Get Weekly KPIs'], [4, 'Simulate Anomaly (test)', [{ json: {} }], 'Detect Anomalies'], [5, 'ML Webhook', body({ action: 'forecast' }), 'Forecast', true],
    [6, 'Run Test Suite', [{ json: {} }], 'Get Test Cases'], [7, 'Ingest Webhook', body({ file_url: cleanUrl }), 'Upload to Staging', true], [8, 'Decision Webhook', ask('Revenue?'), 'Safety Precheck', true],
    [9, 'Run Now', [{ json: {} }], 'Get Leakage'], [10, 'Run Now', [{ json: {} }], 'Run Churn Prevention'], [11, 'Run Now', [{ json: {} }], 'Forecast'], [12, 'What-If Webhook', body({}), 'Simulate', true],
    [13, 'Run Now', [{ json: {} }], 'Get Recommendations'], [14, 'Run Now', [{ json: {} }], 'Refresh Risks'], [15, 'Root Cause Webhook', body({}), 'Get Root Cause', true],
    [16, 'Approval Request Webhook', body(fx), 'Create Approval', true], [17, 'Strategy Webhook', body(fx), 'Get Incident', true], [18, 'Closed Loop Webhook', body({ mode: 'replay' }), 'Run Closed Loop (replay)'],
    [20, 'Run Now', [{ json: {} }], 'Executive Summary']];
  for (const [n, startName, items, failNode, webhook] of ERR) {
    await test(n, `forced failure of "${failNode}"`, startName, items, { fail: { [failNode]: 503 } }, (run, sh) => {
      need(sh.handledErrors.some(h => h.startsWith(failNode)), 'error output not used'); need(callsHave(sh, 'POST /errors/report'), 'not reported to /errors/report'); need(callsHave(sh, 'POST /automation/runs'), 'failed run not logged');
      if (webhook) need(run.responseCode === 502 || run.response?.error === 'workflow_failed', 'caller got no 502'); });
  }

  // ---- summary
  log(`\n${'WF'.padEnd(6)} ${'tests'.padEnd(6)} ${'passed'.padEnd(7)} nodes run (max)`);
  for (let n = 1; n <= 20; n++) {
    const rs = RESULTS.filter(r => r.wf === n);
    const wfn = WFS[fileOf(n)].wf;
    log(`WF-${String(n).padStart(2, '0')} ${String(rs.length).padEnd(6)} ${String(rs.filter(r => r.ok).length).padEnd(7)} ${Math.max(0, ...rs.map(r => r.nodes))} of ${wfn.nodes.length} nodes`);
    if (!rs.length) fail(`WF-${n}: no dry run`);
  }
  log('\nSTUBBED (not real): ' + [...STUB_NOTES].join('; '));
  log(`REAL: every HTTP call to the InsightFlow API (${RESULTS.reduce((a, r) => a + r.api, 0)} calls), Code nodes, expressions, IF/Switch, Wait resume, sub-workflow calls. ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  log(`\n${failures ? `FAILED: ${failures} problem(s)` : 'ALL 20 WORKFLOW DRY RUNS PASSED'}`);
  fileServer.close();
  process.exit(failures ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(1); });git add testing/n8n_dry_run.mjs