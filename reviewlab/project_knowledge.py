"""Explicitly confirmed, versioned project context. Never reads dataset/evaluation storage."""
from fnmatch import fnmatchcase
from .domain import digest, now, require, text, uid


class ProjectKnowledge:
    def __init__(self, store):
        self.store = store

    def create(self, payload):
        require(payload.get("confirmed") is True, "项目资料必须由人工确认后才能发布")
        repository_id = text(payload.get("repository_id"), "仓库 ID", 200)
        require(any(c["repository_id"] == repository_id for c in self.store.list("changes")), "请先导入该仓库的代码变更")
        entries = payload.get("entries")
        require(isinstance(entries, list) and 0 < len(entries) <= 50, "项目资料需要 1–50 条约束")
        clean = []
        for item in entries:
            pattern = text(item.get("path_glob", "*"), "适用路径", 500)
            require(not pattern.startswith("/") and ":" not in pattern and ".." not in pattern.split("/"), "适用路径不能越过仓库")
            clean.append({"path_glob": pattern, "content": text(item.get("content"), "资料内容", 10000),
                          "source": text(item.get("source"), "业务规则来源", 1000)})
        require(sum(len(e["content"]) for e in clean) <= 30000, "项目资料总长度超过 30000 字")
        value = {"id": uid("knowledge"), "repository_id": repository_id, "name": text(payload.get("name"), "资料名称", 200),
                 "entries": clean, "confirmed_at": now(), "source_kind": "human_confirmed_project_spec"}
        value["config_hash"] = digest(value)
        return self.store.put("project_knowledge", value)

    def select(self, key, change):
        value = self.store.get("project_knowledge", key)
        require(value["repository_id"] == change["repository_id"], "项目资料与代码仓库不匹配")
        return {**value, "entries": [entry for entry in value["entries"] if any(
            fnmatchcase(path, entry["path_glob"]) for path in change["changed_files"])]}
