const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { ConfigLoader } = require('../../dist/config/loader');
const { MountPlanner, WOW_CONTAINER_DIR } = require('../../dist/container/mounts');
const {
  wowEnvironment,
  wowLaunchCommand,
  shouldRedirectWowStdin,
  isWowPrintInvocation
} = require('../../dist/container/runner');

const tempHome = fs.mkdtempSync(path.join(os.tmpdir(), 'bantha-wow-test-'));
const loader = new ConfigLoader(path.join(tempHome, '.bantha'));
const config = loader.loadAll();
const planner = new MountPlanner(config);

const wowPlan = planner.planMounts('/tmp', 'wow');
const wowMount = wowPlan.mounts.find(m => m.destination === WOW_CONTAINER_DIR);
assert(wowMount, 'wow guest directory is mounted');
assert.strictEqual(wowMount.type, 'bind');
assert.strictEqual(wowMount.mode, 'rw');
assert(wowMount.source.endsWith(path.join('data', 'wow')), 'wow guest source is data/wow');

for (const agent of ['pi', 'crush', 'hermes', 'goose']) {
  const plan = planner.planMounts('/tmp', agent);
  assert(!plan.mounts.some(m => m.destination === WOW_CONTAINER_DIR), `${agent} must not mount the wow guest directory`);
  assert(!plan.mounts.some(m => m.source && m.source.endsWith(path.join('data', 'wow'))), `${agent} must not mount data/wow`);
}

assert.deepStrictEqual(wowEnvironment(), {
  PI_OFFLINE: '1',
  PI_CLIPBOARD_OSC52: '1',
  PI_CODING_AGENT_DIR: WOW_CONTAINER_DIR,
  PI_CODING_AGENT_SESSION_DIR: `${WOW_CONTAINER_DIR}/sessions`,
  WOW_DIR: WOW_CONTAINER_DIR,
  WOW_STATE_DIR: `${WOW_CONTAINER_DIR}/runs`,
  WOW_PI_MODELS_TEMPLATE: '/opt/sandbox/pi_models.json.template'
});

assert(isWowPrintInvocation(['--print', 'hello']));
assert(isWowPrintInvocation(['-p', 'hello']));
assert(!isWowPrintInvocation([]));
assert.deepStrictEqual(wowLaunchCommand(['--print', 'hello'], false), ['pi', '--offline', '-na', '--print', 'hello']);
const redirected = wowLaunchCommand(['--print', 'hello'], true);
assert.strictEqual(redirected[0], 'sh');
assert(redirected.some(arg => arg.includes('/dev/null')), 'headless wow redirects stdin from /dev/null');
assert(shouldRedirectWowStdin(['--print'], false));
assert(!shouldRedirectWowStdin(['--print'], true));
assert(!shouldRedirectWowStdin([], false));

fs.rmSync(tempHome, { recursive: true, force: true });
console.log('ALL WOW PROFILE TESTS PASSED!');
