"""Read Git without checkout; retain exact regular-file blobs in immutable ZIP snapshots."""
from __future__ import annotations
import hashlib
import io
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from .domain import DomainError, bounded_int, digest, require, safe_path, uid, now

MAX_REPO_BYTES = 256 * 1024 * 1024
MAX_DIFF_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024

def git(repo, *args, binary=False):
    executable = os.environ.get("REVIEWLAB_GIT", "git")
    try:
        completed = subprocess.run(
            [executable, "-c", "core.quotepath=false", "-C", str(repo), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DomainError("Git 不可用或超时；检查 REVIEWLAB_GIT 与仓库路径") from exc
    if completed.returncode:
        raise DomainError("Git 操作失败：" + completed.stderr.decode("utf-8", "replace")[:2000])
    return completed.stdout if binary else completed.stdout.decode("utf-8", "replace").strip()

class RepositoryStore:
    def __init__(self, root):
        self.root = Path(root).resolve() / "snapshots"
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, repo, revision):
        require(isinstance(revision, str) and re.fullmatch(r"[\w./~^@{}-]{1,200}", revision)
                and not revision.startswith("-"), "Commit ID / 引用不合法")
        return git(repo, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")

    def list_commits(self, repo_path, limit=100, offset=0):
        require(isinstance(repo_path, str) and repo_path.strip(), "仓库路径不能为空")
        repo = Path(repo_path.strip()).expanduser().resolve()
        require(repo.is_dir(), "仓库目录不存在")
        require(git(repo, "rev-parse", "--is-bare-repository") in ("true", "false"),
                "路径不是 Git 仓库")
        limit = bounded_int(limit, 1, 200, "提交数量")
        offset = bounded_int(offset, 0, 1000000, "提交偏移")
        try:
            head = git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
        except DomainError:
            head = None  # Unborn branch / empty repository.
        try:
            branch = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
        except DomainError:
            branch = None  # Detached HEAD, including commits not reachable from a ref.

        fmt = "%H%x00%h%x00%s%x00%an%x00%aI%x00%D%x00%P"

        def records(raw):
            fields = raw.decode("utf-8", "replace").split("\0")
            if fields and not fields[-1]:
                fields.pop()
            require(len(fields) % 7 == 0, "无法解析 Git 提交记录")
            return [
                {"sha": fields[i], "short_sha": fields[i+1], "subject": fields[i+2],
                 "author": fields[i+3], "authored_at": fields[i+4], "refs": fields[i+5],
                 "parents": fields[i+6].split()}
                for i in range(0, len(fields), 7)
            ]

        raw = git(repo, "log", "--all", *([head] if head else []), "--topo-order",
                  "-z", "--format=" + fmt, "-n", str(limit+1), "--skip=" + str(offset), binary=True)
        page = records(raw)
        has_more = len(page) > limit
        page = page[:limit]
        defaults = records(git(repo, "show", "-s", "-z", "--format=" + fmt, head, binary=True)) if head else []
        parent = defaults[0]["parents"][0] if defaults and defaults[0]["parents"] else None
        if parent:
            defaults += records(git(repo, "show", "-s", "-z", "--format=" + fmt, parent, binary=True))
        return {
            "repository_path": str(repo), "repository_name": repo.name, "branch": branch,
            "head_commit": head, "default_head_commit": head, "default_base_commit": parent,
            "commits": page, "default_commits": defaults, "has_more": has_more,
            "next_offset": offset + len(page),
        }

    def snapshot_path(self, repository_id, commit):
        require(re.fullmatch(r"repo_[a-f0-9]{24}", repository_id or ""), "仓库 ID 不合法")
        require(re.fullmatch(r"[a-f0-9]{40,64}", commit or ""), "Commit ID 不合法")
        return self.root / repository_id / (commit + ".zip")

    def capture(self, repo, repository_id, commit):
        target = self.snapshot_path(repository_id, commit)
        if target.exists():
            return self.manifest(repository_id, commit)
        tree = git(repo, "ls-tree", "-rz", "--full-tree", commit, binary=True)
        entries, omitted = [], []
        for line in tree.split(b"\0"):
            if not line:
                continue
            meta, raw_path = line.split(b"\t", 1)
            mode, kind, sha = meta.decode("ascii").split()
            path = safe_path(raw_path.decode("utf-8", "strict"))
            if mode not in ("100644", "100755") or kind != "blob":
                omitted.append({"path": path, "mode": mode})
            else:
                entries.append((path, sha, mode))
        require(len(entries) <= 30000, "首版单个快照最多支持 30000 个文件")
        # Batch reads preserve exact blobs, unaffected by export-ignore or export-subst.
        executable = os.environ.get("REVIEWLAB_GIT", "git")
        payload = ("\n".join(e[1] for e in entries) + "\n").encode() if entries else b""
        try:
            result = subprocess.run([executable, "-C", str(repo), "cat-file", "--batch"],
                                    input=payload, capture_output=True, timeout=120,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DomainError("读取代码快照失败或超时") from exc
        require(result.returncode == 0, "读取 Git blobs 失败")
        require(len(result.stdout) <= MAX_REPO_BYTES, "首版快照上限为 256 MiB")
        stream = io.BytesIO(result.stdout)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(uid("snapshot") + ".tmp")
        total = 0
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path, sha, mode in entries:
                    header = stream.readline().decode().strip().split()
                    require(len(header) == 3 and header[0] == sha and header[1] == "blob",
                            "Git blob 输出不完整")
                    size = int(header[2])
                    data = stream.read(size)
                    require(len(data) == size and stream.read(1) == b"\n", "Git blob 内容不完整")
                    total += size
                    require(total <= MAX_REPO_BYTES, "首版快照上限为 256 MiB")
                    archive.writestr(path, data)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return {"file_count": len(entries), "bytes": total, "omitted_entries": omitted,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}

    def manifest(self, repository_id, commit):
        path = self.snapshot_path(repository_id, commit)
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
        return {"file_count": len(entries), "bytes": sum(x.file_size for x in entries),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def import_change(self, repo_path, base, head, mode="direct", title=""):
        require(mode in ("direct", "merge_base"), "比较模式应为 direct 或 merge_base")
        require(isinstance(repo_path, str) and repo_path.strip(), "仓库路径不能为空")
        repo = Path(repo_path).expanduser().resolve()
        require(repo.is_dir(), "仓库目录不存在")
        require(git(repo, "rev-parse", "--is-bare-repository") in ("true", "false"), "路径不是 Git 仓库")
        actual_base, actual_head = self.resolve(repo, base), self.resolve(repo, head)
        diff_base = git(repo, "merge-base", actual_base, actual_head) if mode == "merge_base" else actual_base
        repository_id = "repo_" + hashlib.sha256(str(repo).encode()).hexdigest()[:24]
        diff = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--find-renames",
                   "--binary", diff_base, actual_head, "--", binary=True)
        require(len(diff) <= MAX_DIFF_BYTES, "变更超过 2 MiB，请缩小 commit 范围")
        base_meta = self.capture(repo, repository_id, diff_base)
        head_meta = self.capture(repo, repository_id, actual_head)
        changed = git(repo, "diff", "--name-only", "-z", diff_base, actual_head, "--", binary=True)
        return {
            "id": uid("change"), "title": title.strip() or repo.name + ": " + base[:8] + " → " + head[:8],
            "repository_id": repository_id, "repository_name": repo.name,
            "source_path": str(repo), "requested_base_commit": actual_base,
            "head_commit": actual_head, "comparison_mode": mode,
            "resolved_diff_base_commit": diff_base,
            "diff": diff.decode("utf-8", "replace"), "diff_hash": hashlib.sha256(diff).hexdigest(),
            "changed_files": [x.decode("utf-8", "replace") for x in changed.split(b"\0") if x],
            "snapshots": {"base": base_meta, "head": head_meta}, "created_at": now()
        }

    def commit(self, change, side):
        require(side in ("base", "head"), "side 应为 base 或 head")
        return change["resolved_diff_base_commit"] if side == "base" else change["head_commit"]

    def files(self, change, side="head"):
        path = self.snapshot_path(change["repository_id"], self.commit(change, side))
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()

    def read(self, change, path, side="head", start=1, count=160):
        path = safe_path(path)
        location = self.snapshot_path(change["repository_id"], self.commit(change, side))
        with zipfile.ZipFile(location) as archive:
            try:
                info = archive.getinfo(path)
            except KeyError:
                raise DomainError("文件不在该代码快照中")
            require(info.file_size <= MAX_FILE_BYTES, "文件超过 2 MiB，首版不提供读取")
            data = archive.read(path)
        require(b"\0" not in data, "无法读取二进制文件")
        lines = data.decode("utf-8", "replace").splitlines()
        require(1 <= start <= max(1, len(lines)), "起始行超出文件范围")
        return {"path": path, "side": side, "start_line": start,
                "total_lines": len(lines), "content": "\n".join(lines[start-1:start-1+count])}

    def validate_finding(self, change, finding):
        for anchor in [finding, *finding.get("evidence", [])]:
            result = self.read(change, anchor["path"], anchor["side"], anchor["start_line"], 1)
            require(anchor.get("end_line", anchor["start_line"]) <= result["total_lines"],
                    "Finding 行号超出快照范围")
        return finding

    def verify(self, change):
        for side in ("base", "head"):
            meta = self.manifest(change["repository_id"], self.commit(change, side))
            require(meta["sha256"] == change["snapshots"][side]["sha256"], "快照校验失败，代码文件可能已被修改")

    def unpack(self, change, target):
        target = Path(target).resolve()
        for side in ("base", "head"):
            root = target / side
            root.mkdir(parents=True, exist_ok=True)
            source = self.snapshot_path(change["repository_id"], self.commit(change, side))
            expected = change["snapshots"][side]["sha256"]
            require(hashlib.sha256(source.read_bytes()).hexdigest() == expected, "快照校验失败，代码文件可能已被修改")
            with zipfile.ZipFile(source) as archive:
                for info in archive.infolist():
                    path = safe_path(info.filename)
                    dest = (root / path).resolve()
                    require(dest.is_relative_to(root), "快照路径越界")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as src, dest.open("wb") as out:
                        shutil.copyfileobj(src, out)
        (target / "change.diff").write_text(change["diff"], encoding="utf-8")
        # Only task metadata is delivered; annotation and dataset information never enter this directory.
        return target
