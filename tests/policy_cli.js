// Test bridge: runs the exact policy engine used inside n8n.
// stdin: {"op":"validate","output":{...}} | {"op":"apply","llm":{...}|null,"policy":{...},"ctx":{...}}
// stdout: JSON result
const engine = require('../workflows/src/policy_engine.js');
let buf = '';
process.stdin.on('data', d => { buf += d; });
process.stdin.on('end', () => {
  const req = JSON.parse(buf);
  const out = req.op === 'validate'
    ? { errors: engine.validateTriageOutput(req.output) }
    : engine.applyPolicy(req.llm, req.policy, req.ctx || {});
  process.stdout.write(JSON.stringify(out));
});
