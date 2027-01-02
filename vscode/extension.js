'use strict';
const vscode = require('vscode');
const cp = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const execute = require('node:util').promisify(cp.execFile);
const watchers = new Map();
const panels = new Set();

function interpreter() {
  const configured = vscode.workspace.getConfiguration('agentnet').inspect('python')?.globalValue;
  const exe = configured || path.join(os.homedir(), '.agentnet','runtime','1.6.0',
    process.platform==='win32'?'Scripts/python.exe':'bin/python');
  if (!path.isAbsolute(exe)) throw Error('Select an absolute interpreter path in user settings.');
  return exe;
}

function securePage(html) {
  const nonce=crypto.randomBytes(24).toString('hex');
  const source=html.replace("script-src 'unsafe-inline'", "script-src 'nonce-"+nonce+"'")
    .replaceAll('<script>', '<script nonce="'+nonce+'">');
  if (!source.includes("script-src 'nonce-"+nonce+"'")) throw Error('Unexpected viewer');
  return source;
}

async function invoke(root, args) {
  const python=interpreter();
  const result=await execute(python,['-I','-m','agentnet',...args],
    {cwd:path.dirname(python),encoding:'utf8',timeout:180000,maxBuffer:8000000,windowsHide:true});
  return JSON.parse(result.stdout);
}

async function panel(root,title,args) {
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'agentnet-'));
  try {
    const dest=path.join(dir,'view.html');
    try {
      await invoke(root,['-p',root,...args,dest]);
    } catch (e) {
      if (args[0]!=='preflight' || ![1,3].includes(e.code)) throw e;
    }
    const html=securePage(await fs.readFile(dest,'utf8'));
    const view=vscode.window.createWebviewPanel('agentnet.view',title,vscode.ViewColumn.Beside,
      {enableScripts:true,localResourceRoots:[],enableCommandUris:false});
    panels.add(view);
    view.onDidDispose(()=>panels.delete(view));
    view.webview.html=html;
  } finally {
    await fs.rm(dir,{recursive:true,force:true});
  }
}

function stop(root) {
  const child=watchers.get(root);
  watchers.delete(root);
  if (child) child.kill();
}

async function action(name,term) {
  if (!vscode.workspace.isTrusted) return;
  const folders=vscode.workspace.workspaceFolders;
  const selected=folders?.length===1?folders[0]:await vscode.window.showWorkspaceFolderPick();
  if (!selected) return;
  const root=selected.uri.fsPath, prefix=['-p',root];
  if (name==='onboard') {
    const result=await invoke(root,['onboard',root]);
    vscode.window.showInformationMessage('AgentNet indexed '+result.nodes+' records. Try '+(result.first_query||'a tracked source file')+'.');
    return result.nodes;
  }
  if (name==='preflight') return panel(root,'Patch preflight',['preflight','--html']);
  if (name==='graph') {
    const editor=vscode.window.activeTextEditor;
    const word=editor?.document.getWordRangeAtPosition(editor.selection.active);
    const query=typeof term==='string'?term:await vscode.window.showInputBox({title:'AgentNet evidence',prompt:'Search a ticket, symbol or phrase',
      value:word?editor.document.getText(word):''});
    if (!query?.trim()) return;
    const result=await invoke(root,[...prefix,'route','--',query.trim()]);
    const choices=[...new Set([...(result.ticket?['src/'+result.ticket]:[]),
      ...(result.evidence||[]).map(row=>row.id)])];
    if (!choices.length) return vscode.window.showInformationMessage('No evidence found. Check the query or refresh your index.');
    const id=choices.length===1?choices[0]:await vscode.window.showQuickPick(choices,{title:'Choose a starting point'});
    if (id) await panel(root,'Evidence graph',['graph',id]);
    return;
  }
  if (name==='access') {
    const choice=await vscode.window.showQuickPick(['Inspect sources','Suspend index','Grant 15 minutes','Remove local limit and recheck'],
      {title:'Manage this project’s local index'});
    if (!choice) return;
    if (choice!=='Inspect sources') {
      const confirm=await vscode.window.showWarningMessage(choice+' for '+root+'?',{modal:true},'Apply');
      if (confirm!=='Apply') return;
      stop(root);
      for (const view of [...panels]) view.dispose();
      const args=choice==='Suspend index'?['--suspend']:choice==='Grant 15 minutes'?['--lease-minutes','15']:['--resume'];
      await invoke(root,[...prefix,'access',...args]);
    }
    return panel(root,'Connector access',['access','--html']);
  }
  if (name==='stop') {
    stop(root);
    return vscode.window.showInformationMessage('Background indexing stopped.');
  }
  if (name==='watch' && !watchers.has(root)) {
    const python=interpreter();
    const child=cp.spawn(python,['-I','-m','agentnet',...prefix,'watch','--auto','--interval','60'],
      {cwd:path.dirname(python),windowsHide:true,stdio:['ignore','pipe','pipe']});
    watchers.set(root,child);
    let ready=false;
    child.stdout.on('data',()=>{if(!ready){ready=true;vscode.window.showInformationMessage('AgentNet is watching this project.');}});
    child.stderr.on('data',()=>{if(ready){ready=false;vscode.window.showWarningMessage('Index refresh failed. Check access and configuration.');}});
    function closed(){
      if (watchers.get(root)===child) {
        watchers.delete(root);
        vscode.window.showErrorMessage('AgentNet watcher stopped. Check the interpreter and onboarding.');
      }
    }
    child.once('error',closed);
    child.once('close',closed);
  }
}

function activate(context) {
  for (const name of ['onboard','graph','watch','stop','access','preflight']) {
    context.subscriptions.push(vscode.commands.registerCommand('agentnet.'+name,async(term)=>{
      try { return await action(name,term); }
      catch { vscode.window.showErrorMessage('AgentNet could not finish. Check the runtime, index freshness and local access.'); }
    }));
  }
  context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(e=>{
    for(const folder of e.removed) stop(folder.uri.fsPath);
  }));
}

function deactivate() {
  for(const root of [...watchers.keys()]) stop(root);
  for(const view of [...panels]) view.dispose();
}
module.exports={activate,deactivate};
