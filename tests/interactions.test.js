// Run: NODE_PATH=tests/stubs/node_modules node --test tests/interactions.test.js
const test = require('node:test');
const assert = require('node:assert');
const crypto = require('node:crypto');

const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
Object.assign(process.env, {
  PUBLIC_KEY: publicKey.export({ format: 'der', type: 'spki' }).subarray(12).toString('hex'),
  GUILD_ID: 'nc2', JANITOR: 'janitor-fn', RULES: 'rules-fn', UNPLAYED: 'unplayed-fn',
  SECTIONS: JSON.stringify(['Trading', 'Scheduling']),
});
const { sent } = require('@aws-sdk/client-lambda');
const ix = require('../src/interactions/index.js');

async function call(interaction, key = privateKey) {
  const body = JSON.stringify(interaction), ts = '1700000000';
  const sig = crypto.sign(null, Buffer.from(ts + body), key).toString('hex');
  const res = await ix.handler({ headers: { 'x-signature-timestamp': ts, 'x-signature-ed25519': sig }, body });
  return { status: res.statusCode, data: res.body.startsWith('{') ? JSON.parse(res.body) : res.body };
}
const cmd = (name, permissions, options = [], guild = 'nc2') =>
  ({ type: 2, guild_id: guild, token: 't', data: { name, options }, member: { permissions, user: { username: 'u' } } });
const MEMBER = '0', COMMISH = String(1n << 4n); // 16 = Manage Channels

test('requests not signed by Discord are refused', async () => {
  const other = crypto.generateKeyPairSync('ed25519').privateKey;
  assert.strictEqual((await call(cmd('rules', MEMBER), other)).status, 401);
});

test('Discord PING is answered', async () => {
  assert.deepStrictEqual((await call({ type: 1 })).data, { type: 1 });
});

test('/clear-archive and /unplayed need Manage Channels', async () => {
  sent.length = 0;
  for (const name of ['clear-archive', 'unplayed']) {
    const r = await call(cmd(name, MEMBER));
    assert.match(r.data.data.content, /Manage Channels/, name);
  }
  assert.strictEqual(sent.length, 0, 'nothing may run for a member');
});

test('a commish running /clear-archive starts a delete run, private reply', async () => {
  sent.length = 0;
  const r = await call(cmd('clear-archive', COMMISH));
  assert.deepStrictEqual(r.data, { type: 5, data: { flags: 64 } });
  assert.strictEqual(sent[0].FunctionName, 'janitor-fn');
  assert.strictEqual(JSON.parse(sent[0].Payload).dry_run, false);
});

test('/rules works for anyone, public and silent', async () => {
  sent.length = 0;
  const r = await call(cmd('rules', MEMBER, [{ name: 'search', value: 'fw' }]));
  assert.deepStrictEqual(r.data, { type: 5, data: { flags: 4096 } });
  assert.deepStrictEqual(JSON.parse(sent[0].Payload).query, 'fw');
});

test('commands from another server are refused', async () => {
  sent.length = 0;
  const r = await call(cmd('clear-archive', COMMISH, [], 'other-server'));
  assert.match(r.data.data.content, /Not available/);
  assert.strictEqual(sent.length, 0);
});

test('autocomplete suggests sections', async () => {
  const r = await call({ type: 4, guild_id: 'nc2', data: { name: 'rules', options: [{ name: 'search', value: 'tra', focused: true }] } });
  assert.deepStrictEqual(r.data.data.choices.map(c => c.name), ['tra', 'Trading']);
});
