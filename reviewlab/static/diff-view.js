import {h} from "./api.js";

// Git quotes unusual paths using C escapes, including UTF-8 octal bytes.
function unquote(value) {
  if (!value.startsWith('"')) return value;
  const bytes=[];
  const encoder=new TextEncoder();
  for(let i=1;i<value.length-1;i++) {
    if(value[i]!=="\\") {const point=String.fromCodePoint(value.codePointAt(i));bytes.push(...encoder.encode(point));i+=point.length-1;continue;}
    const octal=value.slice(i+1).match(/^[0-7]{1,3}/);
    if(octal){bytes.push(parseInt(octal[0],8));i+=octal[0].length;}
    else {i++;bytes.push(...encoder.encode(({t:"\t",n:"\n",r:"\r",b:"\b",f:"\f",v:"\v"})[value[i]]??value[i]));}
  }
  return new TextDecoder().decode(new Uint8Array(bytes));
}
const pathFromMarker=value=>{const path=unquote(value.replace(/\t$/, ""));return path==="/dev/null"?null:path.slice(2);};
export function parseDiff(diff,changedPaths=[]) {
  const blocks=diff.split(/(?=^diff --git )/m).filter(block=>block.startsWith("diff --git "));
  return blocks.map((block,index)=>{
    const lines=block.replace(/\n$/,"").split("\n");
    let oldPath,newPath,status="M",binary=false,added=0,deleted=0,inHunk=false;
    for(const line of lines.slice(1)) {
      if(line.startsWith("@@ "))inHunk=true;
      if(inHunk){if(line.startsWith("+"))added++;if(line.startsWith("-"))deleted++;continue;}
      if(line.startsWith("--- "))oldPath=pathFromMarker(line.slice(4));
      if(line.startsWith("+++ "))newPath=pathFromMarker(line.slice(4));
      if(line.startsWith("rename from ")){oldPath=unquote(line.slice(12));status="R";}
      if(line.startsWith("rename to "))newPath=unquote(line.slice(10));
      if(line.startsWith("copy from ")){oldPath=unquote(line.slice(10));status="C";}
      if(line.startsWith("copy to "))newPath=unquote(line.slice(8));
      if(line.startsWith("new file mode "))status="A";
      if(line.startsWith("deleted file mode "))status="D";
      if(line.startsWith("Binary files ")||line==="GIT binary patch")binary=true;
    }
    const header=lines[0].slice(11);
    const tokens=header.match(/"(?:\\.|[^"\\])*"|[^ ]+/g)||[];
    const fallback=changedPaths.find(path=>header.endsWith(" b/"+path)||header.endsWith(" "+JSON.stringify("b/"+path)))
      ||(tokens.length===2?pathFromMarker(tokens[1]):changedPaths[index]);
    const path=newPath??oldPath??fallback??("文件 "+(index+1));
    return {path,oldPath,newPath,status,binary,added,deleted,lines};
  });
}
const statusNames={A:"新增",M:"修改",D:"删除",R:"重命名",C:"复制"};
function tree(files,selected) {
  const root={dirs:new Map(),files:[]};
  for(const file of files){let node=root;const parts=file.path.split("/");for(const part of parts.slice(0,-1)){if(!node.dirs.has(part))node.dirs.set(part,{dirs:new Map(),files:[]});node=node.dirs.get(part);}node.files.push({...file,name:parts.at(-1)});}
  const render=node=>[...node.dirs].sort(([a],[b])=>a.localeCompare(b)).map(([name,child])=>{
    while(!child.files.length&&child.dirs.size===1){const [nextName,nextChild]=child.dirs.entries().next().value;name+="/"+nextName;child=nextChild;}
    return '<details class="diff-directory" open><summary title="'+h(name)+'">'+h(name)+'/</summary><div class="diff-tree-children">'+render(child)+'</div></details>';}).join("")+node.files.sort((a,b)=>a.name.localeCompare(b.name)).map(file=>'<button type="button" class="diff-file '+(file.path===selected?'selected':'')+'" data-action="select-diff-file" data-path="'+h(file.path)+'" title="'+h(file.path)+' · '+statusNames[file.status]+'" aria-current="'+(file.path===selected?'true':'false')+'"><span class="diff-status status-'+file.status+'">'+file.status+'</span><span class="diff-file-name">'+h(file.name)+'</span></button>').join("");
  return '<aside class="diff-tree" aria-label="修改文件目录"><div class="diff-tree-title">修改文件 <span>'+files.length+'</span></div>'+render(root)+'</aside>';
}
export function renderDiff(change,selectedPath) {
  const files=parseDiff(change.diff,change.changed_files);
  const file=files.find(file=>file.path===selectedPath)||files[0];
  if(!file)return {html:'<div class="code-view" id="code-view"><div class="empty">该范围没有代码差异</div></div>',caption:"Diff · 0 个文件"};
  let oldLine=0,newLine=0,inHunk=false;
  const body=file.lines.slice(0,3000).map(line=>{
    const match=line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
    let kind="",before="",after="";
    if(match){oldLine=Number(match[1]);newLine=Number(match[2]);inHunk=true;kind="hunk";}
    else if(inHunk&&line.startsWith("+")){kind="addition";after=newLine++;}
    else if(inHunk&&line.startsWith("-")){kind="deletion";before=oldLine++;}
    else if(inHunk&&line.startsWith(" ")){before=oldLine++;after=newLine++;}
    return '<div class="code-line '+kind+'"><span class="line-number diff-line-number">'+before+'</span><span class="line-number diff-line-number">'+after+'</span><span class="line-text">'+h(line)+'</span></div>';
  }).join("");
  const note=file.binary?'<div class="diff-note">二进制文件已更改，无法显示文本差异。</div>':file.status==="R"&&file.added+file.deleted===0?'<div class="diff-note">文件已重命名，内容未修改。</div>':"";
  const title=(file.status==="R"||file.status==="C")?file.oldPath+' → '+file.path:file.path;
  return {html:'<div class="diff-layout">'+tree(files,file.path)+'<div class="diff-content"><div class="diff-file-heading"><span class="diff-path">'+h(title)+'</span><span>'+statusNames[file.status]+' · <span class="diff-added">+'+file.added+'</span> <span class="diff-deleted">−'+file.deleted+'</span></span></div><div class="code-view" id="code-view">'+note+body+'</div></div></div>',caption:'Diff · '+file.path+(file.lines.length>3000?' · 当前显示前 3000 行，可切换源码查看完整文件':'')};
}
