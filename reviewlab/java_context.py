"""Optional, content-addressed Java source index; failures explicitly fall back to text search."""
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from .adapters import check_cancel, terminate_tree
from .domain import digest


class JavaContext:
    def __init__(self, root, repositories):
        self.root = Path(root) / "context-index"
        self.repositories = repositories
        self.jar = Path(os.environ.get("REVIEWLAB_JAVA_INDEXER", str(
            Path(__file__).resolve().parents[1] / "java-indexer/target/reviewlab-java-indexer.jar")))

    def build(self, change, event, deadline):
        if not self.jar.is_file():
            return {"status": "unavailable", "limitations": ["Java 索引器未构建，已降级为文本检索。"], "sides": {}}
        self.root.mkdir(exist_ok=True)
        binary = hashlib.sha256(self.jar.read_bytes()).hexdigest()
        sides = {}
        with tempfile.TemporaryDirectory(prefix="index-", dir=self.root) as directory:
            workspace = Path(directory)
            self.repositories.unpack(change, workspace)
            for side in ("base", "head"):
                check_cancel(event, deadline)
                cache = self.root / (digest({"snapshot": change["snapshots"][side]["sha256"], "indexer": binary}) + ".json")
                if cache.is_file():
                    sides[side] = json.loads(cache.read_text(encoding="utf-8"))
                    continue
                output = workspace / (side + ".json")
                limit = min(deadline, time.monotonic()+90)
                with (workspace / "index.log").open("wb") as log:
                    process = subprocess.Popen(["java", "-Xmx512m", "-jar", str(self.jar.resolve()),
                                                str(workspace/side), str(output)], stdout=log, stderr=log,
                                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                                               start_new_session=os.name != "nt")
                    try:
                        while process.poll() is None:
                            check_cancel(event, limit)
                            time.sleep(.1)
                        if process.returncode or not output.is_file():
                            raise ValueError("Java 索引器解析失败")
                    finally:
                        if process.poll() is None:
                            terminate_tree(process)
                        process.wait(timeout=10)
                sides[side] = json.loads(output.read_text(encoding="utf-8"))
                # Unique temporary file plus atomic replace supports simultaneous builds.
                with tempfile.NamedTemporaryFile(dir=self.root, suffix=".tmp", delete=False) as temp:
                    temp.write(output.read_bytes())
                    temporary = Path(temp.name)
                temporary.replace(cache)
        return {"status": "available", "indexer_hash": binary, "sides": sides,
                "limitations": ["Java 索引仅提供静态关系；动态分派、反射、外部依赖及框架装配可能无法解析。"]}
