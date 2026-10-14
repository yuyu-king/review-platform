"""Read-only MCP stdio tools scoped to one run's base/head snapshots.
Standalone entry point; it never imports code or configuration from snapshots.
"""
import argparse
import json
import sys
from pathlib import Path

# The executable is launched with -I; import only our installed, trusted module directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from context_search import search_files
from index_query import query_index
from repository_context import list_documents

MAX_FILE_BYTES = 2 * 1024 * 1024

def tool(name, description, properties, required):
    return {"name":name,"description":description,"inputSchema":{"type":"object","properties":properties,"required":required,"additionalProperties":False},
            "annotations":{"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False}}
SIDE={"type":"string","enum":["base","head"]}
TOOLS=[
    tool("snapshot_list","List recorded repository files; only base/head snapshots are accessible.",{"side":SIDE,"offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":500}},["side"]),
    tool("snapshot_read","Read source lines with exact snapshot line numbers. Use this instead of shell commands.",{"side":SIDE,"path":{"type":"string"},"start":{"type":"integer","minimum":1},"count":{"type":"integer","minimum":1,"maximum":1000}},["side","path"]),
    tool("snapshot_search","Paginated literal search. path accepts a relative glob; follow next_offset until null.",{"side":SIDE,"query":{"type":"string","minLength":1,"maxLength":300},"path":{"type":"string"},"case_sensitive":{"type":"boolean"},"offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":100}},["side","query"])]
TOOLS.append(tool("snapshot_context","Query Java declarations and one-hop static relationships; unresolved is not absent.",
    {"side":SIDE,"operation":{"type":"string","enum":["definitions","at_line","incoming","outgoing","tests"]},
     "path":{"type":"string"},"line":{"type":"integer"},"symbol_id":{"type":"string"},"query":{"type":"string"},
     "offset":{"type":"integer"},"limit":{"type":"integer"}},["side","operation"]))
TOOLS.append(tool("snapshot_project_docs","List snapshot project documentation, scoped AGENTS and wiki. Read selected paths with snapshot_read.",
    {"side":SIDE,"query":{"type":"string"},"offset":{"type":"integer"},"limit":{"type":"integer"}},["side"]))

def integer(value, low, high):
    if type(value) is not int or not low <= value <= high: raise ValueError("Invalid range")
    return value

class SnapshotTools:
    def __init__(self, workspace, audit=None):
        self.workspace=Path(workspace).resolve()
        self.audit=Path(audit) if audit else None
        self.roots={side:(self.workspace/side).resolve() for side in ("base","head")}
        if any(root.parent != self.workspace for root in self.roots.values()):raise ValueError("Invalid snapshot root")

    def root(self, side):
        if side not in self.roots: raise ValueError("side must be base or head")
        return self.roots[side]

    def file(self, side, path):
        root=self.root(side)
        if not isinstance(path,str) or not path or "\x00" in path:raise ValueError("Invalid path")
        path=path.replace("\\","/")
        if path.startswith("/") or ":" in path or any(p in ("", ".", "..", ".git") for p in path.split("/")):raise ValueError("Path must stay inside the snapshot")
        target=(root/path).resolve()
        if root not in target.parents or not target.is_file():raise ValueError("File unavailable inside snapshot")
        if target.stat().st_size > MAX_FILE_BYTES:raise ValueError("File exceeds 2 MiB text read limit")
        return target

    def files(self, side):
        root=self.root(side)
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.is_symlink() and root in p.resolve().parents)

    def text(self, side, path):
        data=self.file(side,path).read_bytes()
        if b"\x00" in data:raise ValueError("Binary file cannot be read as text")
        return data.decode("utf-8","replace").splitlines()

    def call(self, name, args):
        if not isinstance(args,dict):raise ValueError("Arguments must be an object")
        definition=next((t for t in TOOLS if t["name"]==name),None)
        if definition is None:raise ValueError("Unknown read-only tool")
        schema=definition["inputSchema"]
        if set(args)-set(schema["properties"]) or any(key not in args for key in schema["required"]):raise ValueError("Invalid tool arguments")
        side=args["side"];self.root(side)
        if name=="snapshot_list":
            paths=self.files(side);offset=integer(args.get("offset",0),0,10000000);limit=integer(args.get("limit",200),1,500)
            result={"files":paths[offset:offset+limit],"total":len(paths),"next_offset":offset+limit if offset+limit<len(paths) else None}
        elif name=="snapshot_read":
            lines=self.text(side,args["path"]);start=integer(args.get("start",1),1,10000000);count=integer(args.get("count",250),1,1000)
            result={"path":args["path"],"side":side,"total_lines":len(lines),"start_line":start,"lines":[{"line":i+1,"text":line} for i,line in enumerate(lines) if start-1<=i<start-1+count]}
        elif name=="snapshot_project_docs":
            context_path=self.workspace/"project-context.json"
            if context_path.is_symlink():raise ValueError("Invalid project context path")
            value=json.loads(context_path.read_text(encoding="utf-8")) if context_path.is_file() else {}
            result=list_documents(value,side,args.get("query",""),args.get("offset",0),args.get("limit",50))
        elif name=="snapshot_context":
            index_path=self.workspace/"context-index.json"
            if index_path.is_symlink():raise ValueError("Invalid index path")
            index=json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {"status":"unavailable","limitations":["No Java index; use text search."]}
            result=query_index(index,side,args["operation"],**{k:v for k,v in args.items() if k not in ("side","operation")})
        else:
            result=search_files(self.files(side),lambda path:self.text(side,path),args["query"],
                                path=args.get("path"),case_sensitive=args.get("case_sensitive",False),
                                offset=args.get("offset",0),limit=args.get("limit",80))
        if self.audit:
            with self.audit.open("a",encoding="utf-8") as out:
                out.write(json.dumps({"tool":name,"side":side,"path":args.get("path"),"start":args.get("start"),"count":args.get("count"),"offset":args.get("offset",0),"returned_lines":len(result.get("lines",[])),"matches":len(result.get("matches",[])),"truncated":result.get("truncated",False),"skipped":result.get("skipped",[]),"ok":True})+"\n")
        return result

    def handle(self, request):
        if "id" not in request:return None
        response={"jsonrpc":"2.0","id":request["id"]}
        method=request.get("method")
        if method=="initialize":
            requested=request.get("params",{}).get("protocolVersion","2024-11-05")
            version=requested if requested in ("2024-11-05","2025-03-26","2025-06-18") else "2024-11-05"
            response["result"]={"protocolVersion":version,"capabilities":{"tools":{}},"serverInfo":{"name":"reviewlab-snapshots","version":"1.0"}}
        elif method=="ping":response["result"]={}
        elif method=="tools/list":response["result"]={"tools":TOOLS}
        elif method=="tools/call":
            params=request.get("params",{})
            try:
                result=self.call(params.get("name"),params.get("arguments",{}))
                response["result"]={"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}],"isError":False}
            except (ValueError,OSError) as exc:
                if self.audit:
                    with self.audit.open("a",encoding="utf-8") as out:
                        out.write(json.dumps({"tool":params.get("name"),"ok":False,"error":str(exc)})+"\n")
                response["result"]={"content":[{"type":"text","text":str(exc)}],"isError":True}
        else:response["error"]={"code":-32601,"message":"Method not found"}
        return response

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--workspace",required=True);parser.add_argument("--audit")
    args=parser.parse_args();server=SnapshotTools(args.workspace,args.audit)
    for line in sys.stdin:
        try:
            if len(line)>1024*1024:raise ValueError("Request too large")
            response=server.handle(json.loads(line))
        except (ValueError,TypeError,KeyError):response={"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Invalid request"}}
        if response is not None:print(json.dumps(response,ensure_ascii=False),flush=True)

if __name__=="__main__":main()
