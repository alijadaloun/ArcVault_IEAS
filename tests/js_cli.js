// Generic test bridge: stdin {"module":"finops","fn":"buildFinopsReport","args":[...]} -> stdout JSON result
let buf = '';
process.stdin.on('data', d => { buf += d; });
process.stdin.on('end', () => {
  const req = JSON.parse(buf);
  const mod = require('../workflows/src/' + req.module + '.js');
  try { process.stdout.write(JSON.stringify({ ok: true, result: mod[req.fn](...req.args) })); }
  catch (e) { process.stdout.write(JSON.stringify({ ok: false, error: e.message })); }
});
