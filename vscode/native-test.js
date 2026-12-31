'use strict';
const vscode=require('vscode');
const assert=require('node:assert/strict');

exports.run=async function() {
  const extension=vscode.extensions.getExtension('isaac-rnd.agentnet-context');
  assert.ok(extension);
  await extension.activate();
  const commands=await vscode.commands.getCommands(true);
  for(const name of ['onboard','graph','watch','stop','access']){
    assert.ok(commands.includes('agentnet.'+name));
  }
  const count=await vscode.commands.executeCommand('agentnet.onboard');
  assert.ok(count>0,'No indexed records');
  await vscode.commands.executeCommand('agentnet.graph','return_allowed');
  for(let i=0;i<60;i++){
    if(vscode.window.tabGroups.all.some(group=>group.tabs.some(tab=>tab.label==='Evidence graph'))){
      const fs=require('node:fs');
      const path=require('node:path');
      const result={editor:vscode.version,records:count,tab:'Evidence graph'};
      fs.writeFileSync(path.join(process.env.RUNNER_TEMP||require('node:os').tmpdir(),'agentnet-tab.json'),JSON.stringify(result),{flag:'wx'});
      console.log('Opened an AgentNet graph tab in VS Code.');
      return;
    }
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  assert.fail('Graph webview did not open');
};
