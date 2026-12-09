"""Loopback-only local HTTP workbench with CSRF and origin checks."""
from __future__ import annotations
import json
import mimetypes
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from .domain import DomainError, bounded_int, require

STATIC = Path(__file__).parent / "static"

class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, platform):
        self.platform = platform
        self.csrf_token = secrets.token_urlsafe(32)
        super().__init__(address, Handler)

class Handler(BaseHTTPRequestHandler):
    server_version = "ReviewLab/0.1"

    def log_message(self, fmt, *args):
        # Queries and request bodies can contain repository paths. Keep access logs minimal.
        return

    def send_bytes(self, status, raw, content_type="application/json; charset=utf-8", filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition", 'attachment; filename="' + filename + '"')
        self.end_headers()
        self.wfile.write(raw)

    def json(self, data, status=200):
        self.send_bytes(status, json.dumps({"data": data}, ensure_ascii=False).encode("utf-8"))

    def guard(self, write=False):
        host = self.headers.get("Host", "")
        parsed = urlsplit("//" + host)
        require(parsed.hostname in ("localhost", "127.0.0.1") and parsed.port == self.server.server_port,
                "非法 Host")
        origin = self.headers.get("Origin")
        if origin:
            origin_url = urlsplit(origin)
            require(origin_url.scheme == "http" and origin_url.netloc == host, "不允许跨站请求")
        require(self.headers.get("Sec-Fetch-Site", "") not in ("cross-site",), "不允许跨站请求")
        if write:
            require(self.headers.get("X-ReviewLab-Token") == self.server.csrf_token, "会话令牌无效，请刷新页面")
            require(self.headers.get("Content-Type", "").split(";")[0] == "application/json",
                    "写操作必须使用 application/json")

    def do_GET(self):
        try:
            self.guard()
            parts = urlsplit(self.path)
            path = unquote(parts.path)
            segments = path.strip("/").split("/")
            p = self.server.platform
            query = parse_qs(parts.query)
            if path == "/api/session":
                return self.json({"token": self.server.csrf_token})
            if path == "/api/state":
                return self.json(p.state())
            if path == "/api/verification/availability":
                return self.json(p.verification.availability())
            if len(segments) == 3 and segments[:2] == ["api", "changes"]:
                return self.json(p.store.get("changes", segments[2]))
            if len(segments) == 4 and segments[:2] == ["api", "changes"]:
                change = p.store.get("changes", segments[2])
                side = query.get("side", ["head"])[0]
                if segments[3] == "files":
                    return self.json(p.repositories.files(change, side))
                if segments[3] == "file":
                    start = bounded_int(query.get("start", ["1"])[0], 1, 10000000, "起始行")
                    count = bounded_int(query.get("count", ["200"])[0], 1, 1000, "读取行数")
                    return self.json(p.repositories.read(change, query.get("path", [""])[0], side, start, count))
            if len(segments) == 4 and segments[:2] == ["api", "runs"] and segments[3] == "artifacts":
                return self.json(p.reviews.artifacts_for(segments[2]))
            if len(segments) == 4 and segments[:2] == ["api", "experiments"] and segments[3] == "report":
                return self.json(p.evaluation.report(segments[2]))
            if len(segments) == 4 and segments[:2] == ["api", "datasets"] and segments[3] == "export":
                value = p.datasets.export_version(segments[2])
                return self.send_bytes(200, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"),
                                       filename=segments[2]+".json")
            if path.startswith("/api/"):
                return self.send_bytes(404, b'{"error":"Unknown endpoint"}')
            relative = path.lstrip("/") or "index.html"
            target = (STATIC / relative).resolve()
            require(target.is_relative_to(STATIC.resolve()) and target.suffix in (".html", ".css", ".js"),
                    "静态文件路径不合法")
            if not target.is_file():
                return self.send_bytes(404, b"Not found", "text/plain")
            mime = mimetypes.guess_type(str(target))[0] or "text/plain"
            self.send_bytes(200, target.read_bytes(), mime + "; charset=utf-8")
        except (DomainError, ValueError, TypeError) as exc:
            self.send_bytes(400, json.dumps({"error": str(exc)}, ensure_ascii=False).encode())
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send_bytes(500, b'{"error":"Internal error; inspect local service"}')

    def do_POST(self):
        try:
            self.guard(write=True)
            size = int(self.headers.get("Content-Length", 0))
            require(0 < size <= 4 * 1024 * 1024, "请求体必须在 1 B–4 MiB 之间")
            body = json.loads(self.rfile.read(size))
            require(isinstance(body, dict), "请求体必须是对象")
            segments = urlsplit(self.path).path.strip("/").split("/")
            p = self.server.platform
            if segments == ["api", "repositories", "commits"]:
                return self.json(p.repositories.list_commits(
                    body.get("repository_path"), body.get("limit", 100), body.get("offset", 0)))
            if segments == ["api", "changes"]:
                result = p.changes.import_change(body)
            elif segments == ["api", "samples"]:
                result = p.datasets.import_sample(body)
            elif segments == ["api", "benchmarks", "import"]:
                result = p.datasets.import_benchmark(body)
            elif segments == ["api", "project-knowledge"]:
                from .project_knowledge import ProjectKnowledge
                result = ProjectKnowledge(p.store).create(body)
            elif segments == ["api", "datasets"]:
                result = p.datasets.freeze(body)
            elif segments == ["api", "reviewers"]:
                result = p.reviews.create_reviewer(body)
            elif len(segments) == 4 and segments[:2] == ["api", "reviewers"]:
                if segments[3] == "update":
                    result = p.reviews.update_reviewer(segments[2], body)
                elif segments[3] == "delete":
                    result = p.reviews.delete_reviewer(segments[2])
                else:
                    raise DomainError("未知操作")
            elif segments == ["api", "runs"]:
                result = p.reviews.create_run(body)
            elif segments == ["api", "verifications"]:
                result = p.verification.create(body.get("review_run_id"), body.get("finding_id"), body.get("mode", "probe"))
            elif len(segments) == 4 and segments[:2] == ["api", "verifications"] and segments[3] == "cancel":
                result = p.verification.cancel(segments[2])
            elif segments == ["api", "evaluations"]:
                result = p.evaluation.score(body)
            elif segments == ["api", "experiments"]:
                result = p.evaluation.create_experiment(body)
            elif len(segments) == 4 and segments[:2] == ["api", "samples"]:
                if segments[3] == "annotations":
                    result = p.datasets.annotate(segments[2], body)
                elif segments[3] == "delete-candidate":
                    result = p.datasets.delete_candidate(segments[2], body)
                elif segments[3] == "merge-candidates":
                    result = p.datasets.merge_candidates(segments[2], body)
                elif segments[3] == "reviewed":
                    result = p.datasets.mark_reviewed(segments[2], body)
                elif segments[3] == "proposals":
                    result = p.datasets.propose(segments[2], body)
                else:
                    raise DomainError("未知操作")
            elif len(segments) == 4 and segments[:2] == ["api", "runs"]:
                if segments[3] == "cancel":
                    result = p.reviews.cancel(segments[2])
                elif segments[3] == "retry":
                    result = p.reviews.retry(segments[2])
                else:
                    raise DomainError("未知操作")
            elif len(segments) == 4 and segments[:2] == ["api", "evaluations"] and segments[3] == "adjudicate":
                result = p.evaluation.adjudicate(segments[2], body)
            elif len(segments) == 4 and segments[:2] == ["api", "evaluations"] and segments[3] == "diagnose-miss":
                result = p.evaluation.diagnose_miss(segments[2], body)
            elif len(segments) == 4 and segments[:2] == ["api", "experiments"] and segments[3] == "cancel":
                result = p.evaluation.cancel(segments[2])
            else:
                raise DomainError("未知 API")
            self.json(result, 201)
        except (DomainError, ValueError, KeyError, TypeError) as exc:
            self.send_bytes(400, json.dumps({"error": str(exc)}, ensure_ascii=False).encode())
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send_bytes(500, b'{"error":"Internal error; inspect local service"}')
