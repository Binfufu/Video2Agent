import {Context} from '@deepseek-ai/cordis'
import {ToolsService,projectToolSchema} from '@deepseek-ai/dsh-tools'
import {SystemPrompt} from '@deepseek-ai/dsh-system-prompt'
import {evaluatePluginCompatibility as check} from '@deepseek-ai/dsh-app-boot'
import {pathToFileURL} from 'node:url'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import path from 'node:path'
// Execute with cwd set to an isolated installation under .promo and with the
// fixture home emitted by scripts/check_video_observation.py. The test launcher
// loads this file via stdin so imports resolve against the sandbox installation.
const root = fs.realpathSync(process.env.V2A_DEV_ROOT)
const promo = fs.realpathSync(path.join(root, '.promo')) + path.sep
const home = fs.realpathSync(process.env.VIDEO2AGENT_HOME)
assert.ok(fs.realpathSync(process.cwd()).startsWith(promo))
const legacy = Boolean(process.env.V2A_OLD_ID)
const videoId = process.env.V2A_OLD_ID || 'vid_highfps'
assert.ok(/^vid_[a-zA-Z0-9_-]+$/.test(videoId))
assert.ok(home.startsWith(promo) && path.basename(path.dirname(home)).startsWith(legacy ? 'pair-' : 'observation-'))
assert.equal(path.basename(home),legacy ? 'baseline' : 'library')
assert.ok(path.isAbsolute(process.env.VIDEO2AGENT_PYTHON))
assert.equal(process.env.VIDEO2AGENT_BIN, undefined)
fs.mkdirSync(path.join(home, 'tools'), { recursive: true })
const settings = path.join(home, 'tools', 'ffmpeg.json')
const cli = {python:process.env.VIDEO2AGENT_PYTHON, prefix:[], source:'detected'}
if (!fs.existsSync(settings)) fs.writeFileSync(settings,JSON.stringify({cli}),{flag:'wx'})
assert.deepEqual(JSON.parse(fs.readFileSync(settings)).cli,cli)
const {testWorkspace}=await import(pathToFileURL(path.join(root,'tests','test_workspace.mjs')).href)
const dir=testWorkspace(process.cwd(),'smoke-')
const plugin=process.env.V2A_CANDIDATE_PLUGIN
  ? fs.realpathSync(process.env.V2A_CANDIDATE_PLUGIN)
  : path.join(root,'packages/dsh-video2agent')
if (process.env.V2A_CANDIDATE_PLUGIN) assert.ok(plugin.startsWith(promo))
for(const file of ['index.js','campaign.js','client.js','package.json','cordis.patch.yml']) fs.copyFileSync(path.join(plugin,file),path.join(dir,file),fs.constants.COPYFILE_EXCL)
const pkg=JSON.parse(fs.readFileSync(path.join(dir,'package.json')))
assert.equal(check(pkg),undefined)
assert.equal(check(pkg, {}, '0.2.1-rc.5'), undefined)
assert.equal(check(pkg, {}, '0.4.0-rc.1'), undefined)
assert.equal(check(pkg, {}, '0.4.0'), undefined)
assert.ok(check(pkg, {}, '0.4.1-alpha.1'))
assert.ok(check({...pkg,peerDependencies:{'@deepseek-ai/dsh':'>=0.2.0-rc.1 <0.3.0-0'}}))
for(const id of pkg.dsh.client.inject)assert.equal(JSON.parse(fs.readFileSync('./node_modules/'+id+'/package.json')).version,'0.3.0-rc.1')
const ctx=new Context()
new SystemPrompt(ctx,{includeRuntimeContext:false,includeHarnessIdentity:false})
new ToolsService(ctx)
import {CommandRuntime} from '@deepseek-ai/dsh-commands'
import {WebServer} from '@deepseek-ai/dsh-host-webserver'
new CommandRuntime(ctx)
// Keep the service unbound. Only verify route registration, not HTTP delivery.
const web = new WebServer(ctx,{host:'127.0.0.1', port:0})
const routes=web.exact

const pluginModule=await import(pathToFileURL(path.join(dir,'index.js')))
assert.ok(pluginModule.Config)
pluginModule.apply(ctx,{})
const tool=ctx.tools.registered('video2agent')
assert.ok(tool)
console.log('tool',tool.name,'routes', routes.size,projectToolSchema(tool,false).name)
assert.ok(routes.has('/api/video2agent/job'))
const args={command:'outline',detail:'state',video_id:videoId}
const result=await tool.execute(args)

assert.equal(result.ok,true)
assert.equal(JSON.parse(result.text).fps,legacy ? 12 : 120)
assert.equal(tool.output.render(args,result)[0].type,'text')
const command=ctx.commands.find(undefined,'video')
assert.ok(command)
const commandResult=await command.handler({rawInput:'overview '+videoId+' --state --json'})
assert.equal(commandResult.kind,'success',commandResult.text)
assert.deepEqual(JSON.parse(commandResult.text),JSON.parse(result.text))
console.log('DSH /video and tool returned the same snapshot')
if (legacy) {
  const read = await tool.execute({command:'read', video_id:videoId})
  assert.equal(read.ok,true,read.text)
  assert.match(read.text,/marigold/)
  assert.match(read.text,/harbor/)
  const found = await tool.execute({command:'find',scope:'library',query:'marigold'})
  assert.equal(found.ok,true,found.text)
  assert.ok(found.text.includes(videoId))
  const shot = await tool.execute({command:'evidence',video_id:videoId,at:'3',images:0})
  assert.equal(shot.ok,true,shot.text)
  assert.match(shot.text,/harbor/)
  for (const value of [result,read,found,shot]) {
    assert.ok(!JSON.stringify(value).replaceAll('\\\\','/').includes(home.replaceAll('\\','/')))
  }
  console.log('0.6.0 library: transcript, search, timestamp and local path checks passed')
}
pluginModule.__test.stopWorker()
import vm from 'node:vm'
function bundle(file){
 let loader
 const scope={window:{__ModuleLoader__:{load(mod){loader=mod}}},console,queueMicrotask,
 document:{createElement(){return {setAttribute(){},remove(){}}},head:{appendChild(){}}},
 setTimeout(){},setInterval(){},clearInterval(){},clearTimeout(){}}
 vm.runInNewContext(fs.readFileSync(file,'utf8'),scope)
 return loader.factory(name=>{assert.equal(name,'react');return {createElement(){}}})
}
const {SlotCore}=bundle('./node_modules/@deepseek-ai/dsh-client-ui-slots/lib/client.js')
const core=new SlotCore()
// Declare only the four slots this plugin uses, matching the DSH 0.3 catalog.
const children={'conversation.input.dock':{kind:'list',scope:'session'},'settings.section':{kind:'list',scope:'root'},'tool.call.toolview':{kind:'keyed',scope:'session'},'plugins.bundle.config':{kind:'keyed',scope:'root'}}
core.register({name:'root',children},()=>null)
const client=bundle(path.join(dir,'client.js'))
client.apply({slots:{inject:(key,f)=>f(),register:(...args)=>core.register(...args)}})
for(const key of Object.keys(children)){console.log(key,core.entries(key).length);assert.ok(core.entries(key).length>0)}
