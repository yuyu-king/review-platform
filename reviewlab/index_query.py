"""Read-only queries over a static Java index."""

def query_index(index, side, operation, *, path=None, line=None, symbol_id=None, query="", offset=0, limit=50):
    if operation not in ("definitions", "at_line", "incoming", "outgoing", "tests"):
        raise ValueError("未知索引查询")
    if side not in ("base", "head") or not isinstance(query, str):
        raise ValueError("索引查询参数不合法")
    if operation in ("incoming", "outgoing", "tests") and (not isinstance(symbol_id, str) or not symbol_id):
        raise ValueError("关系查询需要 symbol_id")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("索引分页范围不合法")
    data = index.get("sides", {}).get(side, {})
    symbols, edges = data.get("symbols", []), data.get("edges", [])
    if operation == "at_line":
        if not isinstance(path, str) or type(line) is not int or line < 1:
            raise ValueError("位置查询需要 path 和 line")
        rows = [s for s in symbols if s["path"] == path and s["line"] <= line <= s["end_line"]]
        rows.sort(key=lambda s: s["end_line"]-s["line"])
    elif operation in ("incoming", "outgoing"):
        rows = [e for e in edges if e.get("target_id" if operation == "incoming" else "source_id") == symbol_id]
    elif operation == "tests":
        callers = {e["source_id"] for e in edges if e.get("target_id") == symbol_id}
        rows = [s for s in symbols if s["id"] in callers and ("/test/" in s["path"] or "test" in s["name"].lower())]
    else:
        rows = [s for s in symbols if query.casefold() in s["signature"].casefold() and (not path or s["path"] == path)]
    return {"status": index.get("status", "unavailable"), "items": rows[offset:offset+limit],
            "next_offset": offset+limit if offset+limit < len(rows) else None,
            "limitations": index.get("limitations", []), "unresolved_count": sum(e["status"] == "unresolved" for e in edges),
            "parse_problem_count": len(data.get("problems", []))}
