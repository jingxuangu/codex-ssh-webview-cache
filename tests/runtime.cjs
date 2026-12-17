// Appended to the synthetic JS harness by test_cache.py. Never run against
// an installed bundle. Exercise VS Code resource selection and fallback.
const assert = require("node:assert/strict");

async function run() {
  const origin = "vscode-local+.vscode-resource.vscode-cdn.net";
  const context = { extensionVersion: "26.1212.42035", logger: { info() {} } };
  const api = {
    env: { remoteName: "ssh-remote" },
    Uri: { from: value => value, joinPath: root => root },
    workspace: { fs: { stat: async () => ({ size: 289690 }) } },
  };
  const view = {
    asWebviewUri: () => ({
      scheme: "https",
      authority: origin,
      toString: () => "https://" + origin + "/cache",
    }),
  };
  const launch = () => setup.call(context, view, api);
  assert.deepEqual(timer, [180000, 180000]);
  assert.equal(unrelated, 30000);
  assert.equal(onPhase("other"), "other");
  assert.equal((await launch()).length, 2);
  assert.equal(base(view), "https://file+.vscode-resource.vscode-cdn.net/cache");
  assert.equal(base({}), "remote");
  api.env.remoteName = "wsl";
  assert.deepEqual(await launch(), ["remote"]);
  assert.equal(base(view), "remote");
  api.env.remoteName = "ssh-remote";
  context.extensionVersion = "other";
  assert.deepEqual(await launch(), ["remote"]);
  context.extensionVersion = "26.1212.42035";
  api.workspace.fs.stat = async () => ({ size: 1 });
  assert.deepEqual(await launch(), ["remote"]);
  api.workspace.fs.stat = async () => { throw new Error("missing"); };
  assert.deepEqual(await launch(), ["remote"]);
  api.workspace.fs.stat = async () => ({ size: 289690 });
  view.asWebviewUri = () => ({ scheme: "https", authority: "unexpected.invalid" });
  assert.deepEqual(await launch(), ["remote"]);
  assert.equal(base(view), "remote");
}
run().catch(error => { console.error(error); process.exitCode = 1; });
