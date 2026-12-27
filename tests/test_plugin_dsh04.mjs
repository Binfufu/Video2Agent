// Offline integration check. Run with a DSH 0.4 installation under .promo
// (the directory containing node_modules) and VIDEO2AGENT_PYTHON set.
// node tests/test_plugin_dsh04.mjs .promo/<test-dir>/runtime [candidate-plugin]
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { testWorkspace } from './test_workspace.mjs'

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const runtime = fs.realpathSync(process.argv[2])
assert.ok(runtime.startsWith(path.join(root, '.promo') + path.sep))
const python = process.env.VIDEO2AGENT_PYTHON
assert.ok(python && path.isAbsolute(python) && fs.statSync(python).isFile())
const work = testWorkspace(runtime, 'smoke-')
const plugin = path.join(work, 'node_modules/dsh-video2agent')
const source = fs.realpathSync(process.argv[3] || path.join(root, 'packages/dsh-video2agent'))
if (process.argv[3]) assert.ok(source.startsWith(path.join(root, '.promo') + path.sep))
fs.mkdirSync(plugin, { recursive: true })
for (const file of ['package.json', 'index.js', 'campaign.js', 'client.js', 'cordis.patch.yml']) {
  fs.copyFileSync(path.join(source, file), path.join(plugin, file), fs.constants.COPYFILE_EXCL)
}
const library = path.join(work, 'library')
process.env.DSH_HOME = path.join(work, 'dsh')
process.env.VIDEO2AGENT_HOME = library
delete process.env.VIDEO2AGENT_BIN
for (const key of ['TMP', 'TEMP', 'TMPDIR']) process.env[key] = work
fs.mkdirSync(path.join(library, 'tools'), { recursive: true })
fs.writeFileSync(path.join(library, 'tools/ffmpeg.json'), JSON.stringify({ cli: { python, prefix: ['-B'] } }))
fs.mkdirSync(path.join(library, 'creator-lists'))
const items = [5, 15, 40].map((play, i) => ({
  video_id: 'BV100000000' + i, uploader_id: '123', published_ts: 1700000000 + i,
  published_at: '2023-11-15', title: i === 2 ? 'Trailer' : 'Tutorial ' + i, stats: { play },
}))
fs.writeFileSync(path.join(library, 'creator-lists/123.json'), JSON.stringify({
  uid: '123', id: 'f'.repeat(32), done: true, total: 3, page: 1, size: 30, items,
}))

const modules = path.join(runtime, 'node_modules', '@deepseek-ai')
const load = (name, file = 'index') => import(pathToFileURL(path.join(modules, name, 'lib', file + '.js')))
const { evaluatePluginCompatibility, loadProfileDirectory } = await load('dsh-app-boot')
const manifest = JSON.parse(fs.readFileSync(path.join(plugin, 'package.json')))
const version = JSON.parse(fs.readFileSync(path.join(modules, 'dsh/package.json'))).version
assert.match(version, /^0\.4\.0(?:-rc\.\d+)?$/)
assert.equal(evaluatePluginCompatibility(manifest), undefined)
for (const other of ['0.2.1-rc.5', '0.3.0-rc.5', '0.4.0-rc.1', '0.4.0']) {
  assert.equal(evaluatePluginCompatibility(manifest, {}, other), undefined)
}
for (const other of ['0.4.0-alpha.3', '0.4.1-alpha.1', '0.5.0']) {
  assert.ok(evaluatePluginCompatibility(manifest, {}, other))
}
fs.writeFileSync(path.join(work, 'package.json'), JSON.stringify({
  name: 'v2a-test', private: true, dsh: { profile: { bundles: [manifest.name] } },
}))
const profile = loadProfileDirectory('dsh', work, path.join(runtime, 'package.json'), { userLayer: false })
assert.deepEqual(profile.skippedBundles, [])
assert.equal(profile.layers[0].packageDir, plugin)
assert.ok(profile.layers[0].patches.length)

const { Context } = await load('cordis')
const { ToolsService, RUN_CODE_NAME, projectToolSchema, assertSupportedJsonSchema } = await load('dsh-tools')
const { ToolStep } = await load('dsh-tools', 'pipeline')
const { SystemPrompt } = await load('dsh-system-prompt')
const { CommandRuntime } = await load('dsh-commands')
const { WebServer } = await load('dsh-host-webserver')
const { NativeToolRegistry } = await load('dsh-tool-registry-native')
const { PtcToolRegistry } = await load('dsh-tool-registry-ptc')
const { NodePtcRuntime } = await load('dsh-ptc-runtime-node')
const { LocalFileSystem } = await load('dsh-fs-local')
const { LocalSubprocessRuntime } = await load('dsh-subprocess-local')
const { SandboxPolicyService } = await load('dsh-sandbox-policy')
const ctx = new Context()
new SystemPrompt(ctx, SystemPrompt.Config({ includeRuntimeContext: false, includeHarnessIdentity: false }))
new ToolsService(ctx)
new CommandRuntime(ctx)
const web = new WebServer(ctx, { host: '127.0.0.1', port: 0 }) // unbound
const v2a = await import(pathToFileURL(path.join(plugin, 'index.js')))
const find = { command: 'find', creator: '123', titles: ['Tutorial'], sort: 'views', saved: true, limit: 1 }

async function execute(name, args, toolStep) {
  const { results } = await ctx.tools.execute({
    calls: [{ id: 'call-' + name, name, arguments: JSON.stringify(args) }],
    toolStep, signal: AbortSignal.timeout(30000),
  })
  const { result } = results[0]
  assert.equal(result.isError, false, result.error?.message)
  return JSON.parse(result.content[0].text)
}

try {
  v2a.apply(ctx, v2a.Config({}))
  assert.ok(web.exact.has('/api/video2agent/job'))
  assert.ok(ctx.commands.find(undefined, 'video'))
  const removeNative = ctx.tools.setRoot(new NativeToolRegistry())
  const step = ToolStep.capture(ctx.tools)
  const definition = step.declarations.find(t => t.name === 'video2agent')
  assert.ok(definition)
  const schema = projectToolSchema(definition, false)
  assertSupportedJsonSchema(schema.parameters)
  assertSupportedJsonSchema(definition.output.schema)
  const native = await execute('video2agent', find, step)
  assert.equal(native.matched, 2)
  assert.deepEqual(native.candidates.map(v => v.video_id), [items[1].video_id])
  removeNative()

  // Only a fixed, offline tool invocation runs in this isolated Node worker.
  new LocalFileSystem(ctx, LocalFileSystem.Config({ cwd: work }))
  new LocalSubprocessRuntime(ctx)
  new SandboxPolicyService(ctx, SandboxPolicyService.Config({ workspaceRoot: work, mode: 'danger-full-access' }))
  const node = new NodePtcRuntime(ctx, NodePtcRuntime.Config({ disableNodeApi: true }))
  const ptc = new PtcToolRegistry(ctx, { name: RUN_CODE_NAME, runtime: node })
  const unmount = ptc.mountRoot()
  try {
    const program = ToolStep.capture(ctx.tools)
    assert.deepEqual(program.declarations.map(t => t.name), [RUN_CODE_NAME])
    const sdk = ptc.renderSdk(program)
    assert.match(sdk, /tools\.video2agent: \(args: \{/)
    for (const key of Object.keys(schema.parameters.properties)) {
      assert.ok(sdk.includes(key + '?:') || sdk.includes(key + ':'), key)
    }
    const throughPtc = await execute(RUN_CODE_NAME, {
      description: 'Filter a saved offline upload list',
      code: 'inspect(await tools.video2agent(' + JSON.stringify(find) + '))',
    }, program)
    assert.deepEqual(throughPtc.candidates, native.candidates)
    console.log('DSH', version, 'native and PTC schemas, dispatch and offline results OK')
  } finally {
    unmount()
  }
} finally {
  v2a.__test.stopWorker()
}
