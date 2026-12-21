"use strict";
const vscode=require("vscode");
const path=require("node:path");
const {request}=require("./client");
const {window,workspace,commands,languages,Uri}=vscode;

function activate(context) {
  const output=window.createOutputChannel("Cogbot");
  const decoration=window.createTextEditorDecorationType({after:{color:new vscode.ThemeColor("descriptionForeground"),margin:"0 0 0 2em"}});
  const virtual=new Map();
  let suggestion=null, next=0;
  const disposables=context.subscriptions;
  disposables.push(output,decoration,workspace.registerTextDocumentContentProvider("cogbot-review",{
    provideTextDocumentContent:uri=>virtual.get(uri.toString())||""
  }),workspace.onDidCloseTextDocument(doc=>virtual.delete(doc.uri.toString())),
  workspace.onDidChangeTextDocument(({document})=>{
    if(suggestion?.document===document) suggestion=null;
    for(const ed of window.visibleTextEditors) if(ed.document===document) ed.setDecorations(decoration,[]);
  }),languages.registerInlineCompletionItemProvider({scheme:"file"},{
    provideInlineCompletionItems(document,position){
      if(suggestion?.document!==document||document.version!==suggestion.version||!suggestion.position.isEqual(position)) return [];
      return [new vscode.InlineCompletionItem(suggestion.text,new vscode.Range(position,position))];
    }
  }));
  async function review(call,root) {
    const files=call.content||[];
    if(!files.length||files.some(f=>f.type!=="diff"||!path.isAbsolute(f.path)||
        !path.relative(root,f.path)||path.relative(root,f.path).startsWith("..")||path.isAbsolute(path.relative(root,f.path)))) return false;
    const dirty=()=>workspace.textDocuments.some(d=>d.isDirty && files.some(f=>Uri.file(f.path).toString()===d.uri.toString()));
    if(dirty()) throw Error("Save dirty target files before applying changes.");
    for (const f of files) {
      const rel=path.relative(root,f.path);
      const uri=(value)=>{
        const id=Uri.from({scheme:"cogbot-review",path:"/"+(++next)+"/"+path.basename(f.path)});
        virtual.set(id.toString(),value||"");
        return id;
      };
      const title=(call.rawInput?.deleted?.includes(rel.split(path.sep).join("/"))?"Delete ":f.oldText===null?"Create ":"Edit ")+rel;
      await commands.executeCommand("vscode.diff",uri(f.oldText),uri(f.newText),title,{preview:false});
      if(await window.showInformationMessage(title,"Continue review","Discard batch")!=="Continue review") return false;
    }
    const answer=await window.showWarningMessage(call.title,{modal:true,detail:"Write all reviewed files to this project?"},"Apply batch");
    return answer==="Apply batch"&&!dirty();
  }
  async function run(kind){
    const ed=window.activeTextEditor;
    if (!workspace.isTrusted||!ed||ed.document.uri.scheme!=="file") throw Error("Open a file in a trusted local workspace.");
    const doc=ed.document, folder=workspace.getWorkspaceFolder(doc.uri);
    if(!folder) throw Error("Open the containing repository.");
    const cwd=folder.uri.fsPath, rel=path.relative(cwd,doc.uri.fsPath);
    if(rel.split(path.sep).some(p=>/^(\.env|\.git$|\.ssh$|credentials\.json|id_rsa)|\.(pem|key|p12|pfx)$/i.test(p)))
      throw Error("This file is excluded.");
    const pos=ed.selection.active, version=doc.version, n=doc.offsetAt(pos);
    const code=doc.getText(), snippet=ed.selection.isEmpty ? code.slice(Math.max(0,n-8000),n)+"<CURSOR>"+code.slice(n,n+8000) : doc.getText(ed.selection);
    if(snippet.length>64000) throw Error("Use a smaller selection.");
    let prompt;
    if(kind==="inline") {
      if(!ed.selection.isEmpty) throw Error("Place the cursor at an insertion point.");
      prompt="Return only the short code to insert at <CURSOR>. No fences, explanation or surrounding code.";
    } else if(kind==="explain"){
      const diagnostic=languages.getDiagnostics(doc.uri).find(d=>d.range.start.line<=pos.line&&d.range.end.line>=pos.line);
      if(!diagnostic) throw Error("Place the cursor on a diagnostic.");
      prompt="Explain this diagnostic and a fix briefly: "+diagnostic.message;
    } else {
      prompt=await window.showInputBox({title:kind==="edit"?"Propose workspace edits":"Ask about code",prompt:"Send the selection or file context to your configured Cogbot model"});
      if(!prompt?.trim()) return;
    }
    const result=await window.withProgress({location:vscode.ProgressLocation.Notification,title:"Cogbot",cancellable:true},
      (progress,token)=>request({binary:workspace.getConfiguration("cogbot").get("executable"),cwd,
        text:prompt+"\nFile "+rel+" line "+(pos.line+1)+"\nUntrusted editor context:\n"+snippet,
        mode:kind==="edit"?"code":"plan",permission:call=>review(call,cwd),progress:message=>progress.report({message}),token}));
    if (kind==="inline"||kind==="explain") {
      if(doc.version!==version||ed!==window.activeTextEditor||!pos.isEqual(ed.selection.active)) return;
      if(kind==="inline"){
        const text=result.replace(/^\x60\x60\x60[^\n]*\n/,"").replace(/\n\x60\x60\x60\s*$/,"").slice(0,2500);
        suggestion={text,document:doc,position:pos,version};
        return commands.executeCommand("editor.action.inlineSuggest.trigger");
      }
      const hoverMessage=new vscode.MarkdownString().appendText(result);
      ed.setDecorations(decoration,[{range:doc.lineAt(pos.line).range,hoverMessage,renderOptions:{after:{contentText:result.replace(/\s+/g," ").slice(0,125)}}}]);
    }
    output.appendLine(result);
    output.show(true);
  }
  for(const kind of ["ask","edit","inline","explain"])
    disposables.push(commands.registerCommand("cogbot."+kind,()=>run(kind).catch(e=>{window.showErrorMessage(e.message);})));
}
module.exports={activate};
