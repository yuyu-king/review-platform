"""Deterministic, resumable literal search shared by API and snapshot MCP."""
from fnmatch import fnmatchcase


def search_files(files, read_lines, query, *, path=None, case_sensitive=False,
                 offset=0, limit=80, check=lambda: None):
    if not isinstance(query, str) or not 1 <= len(query) <= 300:
        raise ValueError("搜索词长度应为 1–300")
    if type(case_sensitive) is not bool or type(offset) is not int or offset < 0:
        raise ValueError("搜索选项不合法")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("搜索页大小应为 1–100")
    if path is not None and (not isinstance(path, str) or path.startswith("/") or
                             ":" in path or ".." in path.split("/")):
        raise ValueError("搜索路径必须是快照内的相对路径或 glob")
    paths = sorted(p for p in files if not path or fnmatchcase(p, path))
    needle = query if case_sensitive else query.casefold()
    matches, skipped, seen, inspected = [], [], 0, 0
    for name in paths:
        check()
        inspected += 1
        try:
            lines = read_lines(name)
        except (ValueError, OSError) as exc:
            skipped.append({"path": name, "reason": str(exc)[:200]})
            continue
        for number, line in enumerate(lines, 1):
            if number % 1000 == 0:
                check()
            if needle not in (line if case_sensitive else line.casefold()):
                continue
            if seen >= offset:
                if len(matches) == limit:
                    return {"matches": matches, "next_offset": offset + limit,
                            "truncated": True, "inspected": inspected, "skipped": skipped}
                matches.append({"path": name, "line": number, "text": line[:2000]})
            seen += 1
    return {"matches": matches, "next_offset": None, "truncated": False,
            "inspected": inspected, "skipped": skipped}
