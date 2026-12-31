// Exercise the real command handlers and installed Python CLI without an editor UI.
const assert=require('node:assert/strict');
const path=require('node:path');
const os=require('node:os');
const fs=require('node:fs');
const Module=require('node:module');
const folder={uri:{fsPath:path.resolve(process.argv[2])}};
const commands={}, pages=[], messages=[];
const errors=[];
const api={
  workspace:{isTrusted:true,workspaceFolders:[folder],
    onDidChangeWorkspaceFolders:()=>({}),getConfiguration:()=>({inspect:()=>({})})},
  commands:{registerCommand:(key,fn)=>{commands[key]=fn;return {}}},
  ViewColumn:{Beside:2},
  window:{
    showInformationMessage:value=>messages.push(value),
    showErrorMessage:value=>errors.push(value),
    showWarningMessage:async()=>'Apply',
    showInputBox:async()=>'return_allowed',
    showQuickPick:async rows=>rows[0],
    createWebviewPanel:(id,title,column,options)=>{
      assert.deepEqual(options.localResourceRoots,[]);
      const page={webview:{},onDidDispose(fn){this.done=fn},dispose(){this.done()}};
      pages.push(page);return page;
    }
  }
};
const loader=Module._load;
Module._load=function(name,...args){return name==='vscode'?api:loader.call(this,name,...args)};
const extension=require('./extension');
Module._load=loader;
(async()=>{
  extension.activate({subscriptions:[]});
  assert.equal(Object.keys(commands).length,6);
  api.workspace.isTrusted=false;
  await commands['agentnet.graph']();
  assert.equal(pages.length,0);
  api.workspace.isTrusted=true;
  await commands['agentnet.onboard']();
  await commands['agentnet.graph']();
  await commands['agentnet.access']();
  await commands['agentnet.preflight']();
  assert.deepEqual(errors,[]);
  assert.equal(pages.length,3);
  assert.match(pages[0].webview.html,/return_allowed/);
  assert.match(pages[1].webview.html,/Connector access/);
  for (let i=0;i<pages.length;i++){
    const html=pages[i].webview.html;
    const nonce=html.match(/script-src 'nonce-([a-f0-9]+)'/)[1];
    assert.ok(html.includes('<script nonce="'+nonce+'">'));
    fs.writeFileSync(path.join(os.homedir(),'view'+i+'.html'),html,{flag:'wx',mode:0o600});
  }
  await commands['agentnet.watch']();
  for(let i=0;i<80&&!messages.some(m=>m.includes('watching'));i++)await new Promise(r=>setTimeout(r,100));
  assert.ok(messages.some(m=>m.includes('watching')));
  await commands['agentnet.stop']();
  console.log('Six extension commands passed with the local CLI and a simulated VS Code API.');
})().catch(err=>{console.error(err);process.exitCode=1}).finally(()=>extension.deactivate());
