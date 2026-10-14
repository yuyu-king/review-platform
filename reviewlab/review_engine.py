"""Reviewer versions and asynchronous, isolated review execution."""
from __future__ import annotations
import json
import copy
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .adapters import Cancelled, SYSTEM_PROMPT, check_cancel, endpoint, run_api, run_cli
from .domain import DomainError, bounded_int, digest, now, parse_findings, parse_json, require, text, uid
from .strategies import builtins, run_deep
from .repository_context import POLICY_VERSION, collect_context, context_hash

class ReviewEngine:
    def __init__(self, store, repositories, datasets):
        self.store, self.repositories, self.datasets = store, repositories, datasets
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="reviewlab")
        self.events = {}
        self.events_lock = threading.Lock()
        self.artifacts = store.root / "runs"
        self.artifacts.mkdir(exist_ok=True)
        for strategy in builtins():
            if not any(s["id"] == strategy["id"] for s in store.list("review_strategies")):
                store.put("review_strategies", strategy)

    def strategy(self, strategy_id=None):
        return self.store.get("review_strategies", strategy_id or "baseline-v1")

    def check_strategy(self, reviewer, strategy):
        require(strategy["kind"] == "baseline" or reviewer["config"]["kind"] in ("codex_cli", "claude_cli"),
                "深度策略当前仅支持 CLI；API 不会自动降级，请选择单轮策略")

    def seed_reviewers(self):
        if self.store.list("reviewer_versions"):
            return
        self.create_reviewer({"name": "Codex CLI", "kind": "codex_cli"})
        self.create_reviewer({"name": "Claude CLI", "kind": "claude_cli"})

    def reviewer_config(self, payload):
        kind = payload.get("kind")
        require(kind in ("openai_compatible", "codex_cli", "claude_cli"), "接入类型不合法")
        config = {
            "name": text(payload.get("name"), "Reviewer 名称", 200), "kind": kind,
            "model": str(payload.get("model", "")).strip(),
            "prompt": str(payload.get("prompt") or SYSTEM_PROMPT),
            "timeout_seconds": bounded_int(payload.get("timeout_seconds", 600), 10, 7200, "超时时间"),
            "executable": str(payload.get("executable", "")).strip(),
            "skip_safe_check": kind == "claude_cli" and payload.get("skip_safe_check") is True,
            "use_tools": bool(payload.get("use_tools", True)),
            "json_mode": bool(payload.get("json_mode", False)),
            "max_rounds": bounded_int(payload.get("max_rounds", 12), 1, 50, "工具轮数"),
            "max_output_tokens": bounded_int(payload.get("max_output_tokens", 4096), 128, 65536, "输出预算"),
            "token_field": payload.get("token_field", "max_tokens"),
            "base_url": str(payload.get("base_url", "")).strip(),
            "api_key_env": str(payload.get("api_key_env", "")).strip()
        }
        require(len(config["prompt"]) <= 30000, "审查 Prompt 过长")
        require(config["token_field"] in ("max_tokens", "max_completion_tokens"), "Token 参数不合法")
        require(not config["api_key_env"] or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", config["api_key_env"]),
                "密钥字段必须填写环境变量名称，不能填写密钥本身")
        require(not re.search(r"sk-(?:proj-)?[A-Za-z0-9_-]{12,}", json.dumps(config)), "配置中疑似含有密钥，请仅使用环境变量名称")
        if kind == "openai_compatible":
            require(config["model"], "API 接入需要指定模型")
            endpoint(config["base_url"])
        for field in ("input_price_per_million", "output_price_per_million"):
            value = payload.get(field)
            try:
                config[field] = float(value) if value not in (None, "") else None
            except (ValueError, TypeError):
                raise DomainError("价格必须是数字")
            require(config[field] is None or 0 <= config[field] <= 100000, "价格超出范围")
        return config

    def create_reviewer(self, payload):
        config = self.reviewer_config(payload)
        return self.store.put("reviewer_versions", {
            "id": uid("reviewer"), "config": config, "config_hash": digest(config), "created_at": now()})

    def active_reviewer(self, key):
        reviewer = self.store.get("reviewer_versions", key)
        require(not reviewer.get("deleted_at"), "该模型接入已删除，请选择其他接入")
        return reviewer

    def preserve_runs(self, reviewer):
        for run in self.store.list("runs"):
            if run["reviewer_version_id"] == reviewer["id"] and not run.get("reviewer_snapshot"):
                self.store.update("runs", run["id"], {"reviewer_snapshot": reviewer})

    def check_editable(self, key):
        for exp in self.store.list("experiments"):
            if exp["status"] in ("queued", "running") and (
                key in exp["reviewer_version_ids"] or key == exp.get("judge_reviewer_version_id")):
                raise DomainError("该接入正在用于实验，请等待实验完成或取消后再修改、删除")

    def update_reviewer(self, key, payload):
        config = self.reviewer_config(payload)
        with self.store.lock:
            reviewer = self.active_reviewer(key)
            self.check_editable(key)
            self.preserve_runs(reviewer)
            return self.store.update("reviewer_versions", key, {
                "config": config, "config_hash": digest(config), "updated_at": now()})

    def delete_reviewer(self, key):
        with self.store.lock:
            reviewer = self.active_reviewer(key)
            self.check_editable(key)
            self.preserve_runs(reviewer)
            return self.store.update("reviewer_versions", key, {"deleted_at": now()})

    def reviewer_status(self, reviewer):
        config = reviewer["config"]
        if config["kind"] == "openai_compatible":
            key_name = config["api_key_env"]
            ready = not key_name or bool(os.environ.get(key_name))
            detail = "就绪" if ready else "缺少环境变量 " + key_name
        else:
            command = config["executable"] or ("codex" if config["kind"] == "codex_cli" else "claude")
            ready = bool(shutil.which(command) or Path(command).is_file())
            detail = "已找到 CLI；登录状态在执行时验证" if ready else "未找到 CLI 可执行文件"
        return {**reviewer, "availability": {"ready": ready, "detail": detail}}

    def event_for(self, key):
        with self.events_lock:
            if key not in self.events:
                self.events[key] = threading.Event()
            return self.events[key]

    def create_run(self, payload, submit=True, *, reviewer_snapshot=None, strategy_snapshot=None):
        with self.store.lock:
            change = self.store.get("changes", payload.get("change_id"))
            reviewer = copy.deepcopy(reviewer_snapshot) if reviewer_snapshot else self.active_reviewer(payload.get("reviewer_version_id"))
            strategy = copy.deepcopy(strategy_snapshot) if strategy_snapshot else self.strategy(payload.get("strategy_id"))
            self.check_strategy(reviewer, strategy)
            knowledge = None
            if payload.get("knowledge_version_id"):
                from .project_knowledge import ProjectKnowledge
                require(strategy["kind"] == "deep", "项目资料当前仅支持深度策略")
                knowledge = ProjectKnowledge(self.store).select(payload["knowledge_version_id"], change)
            purpose = payload.get("purpose", "standalone")
            require(purpose in ("standalone", "annotation", "evaluation"), "运行用途不合法")
            default_timeout = strategy.get("default_timeout_seconds") or reviewer["config"]["timeout_seconds"]
            timeout = bounded_int(payload.get("timeout_seconds", default_timeout),
                                  10, 7200, "超时时间")
            value = self.store.put("runs", {
                "id": uid("run"), "change_id": change["id"], "reviewer_version_id": reviewer["id"],
                "reviewer_config_hash": reviewer["config_hash"], "reviewer_snapshot": reviewer, "purpose": purpose, "status": "queued",
                "strategy_id": strategy["id"], "strategy_snapshot": strategy, "strategy_config_hash": strategy["config_hash"],
                "stages": [], "coverage_limits": [], "candidate_findings": [], "verification_verdicts": [],
                "repeat_index": payload.get("repeat_index", 0), "variant_id": payload.get("variant_id"),
                "knowledge_snapshot": knowledge,
                "repository_context_policy": POLICY_VERSION,
                "timeout_seconds": timeout, "findings": [], "summary": "", "usage": {}, "error": None,
                "parent_run_id": payload.get("parent_run_id"), "experiment_id": payload.get("experiment_id"),
                "created_at": now()
            })
            self.event_for(value["id"])
            if submit:
                self.pool.submit(self.perform, value["id"])
            return value

    def redact(self, value):
        result = value
        for key, secret in os.environ.items():
            if len(secret) >= 10 and any(s in key.upper() for s in ("KEY", "TOKEN", "PASSWORD", "SECRET")):
                result = result.replace(secret, "[REDACTED]")
        return result

    def perform(self, run_id, parent_event=None):
        event = self.event_for(run_id)
        run = self.store.get("runs", run_id)
        started = time.monotonic()
        artifact = self.artifacts / run_id
        artifact.mkdir(exist_ok=True)
        trace_path = artifact / "trace.jsonl"
        deadline = started + run["timeout_seconds"]

        def emit(item):
            with trace_path.open("a", encoding="utf-8") as out:
                out.write(self.redact(json.dumps({**item, "at": now()}, ensure_ascii=False)) + "\n")

        class Combined:
            def is_set(inner):
                return event.is_set() or (parent_event is not None and parent_event.is_set())

        try:
            if Combined().is_set():
                raise Cancelled()
            self.store.update("runs", run_id, {"status": "running", "started_at": now()})
            change = self.store.get("changes", run["change_id"])
            with self.store.lock:
                latest = self.store.get("runs", run_id)
                reviewer = latest.get("reviewer_snapshot") or self.store.get("reviewer_versions", run["reviewer_version_id"])
            config = reviewer["config"]
            if run.get("knowledge_snapshot"):
                config = {**config, "_project_knowledge": run["knowledge_snapshot"]}
            self.repositories.verify(change)
            context = collect_context(self.repositories, change, lambda: check_cancel(Combined(), deadline))
            context = json.loads(self.redact(json.dumps(context, ensure_ascii=False)))
            context["content_hash"] = context_hash(context)
            config = {**config, "_repository_context": context}
            self.store.update("runs", run_id, {"repository_context": context, "coverage_limits": context["limitations"]})
            emit({"type": "repository_context", "policy_version": context["policy_version"],
                  "documents": {side: [d["path"] for d in data["documents"]] for side, data in context["sides"].items()},
                  "limitations": context["limitations"]})
            emit({"type": "start", "change_id": change["id"], "reviewer_version_id": reviewer["id"],
                  "config_hash": reviewer["config_hash"]})
            if config["kind"] == "openai_compatible":
                result = run_api(config, change, self.repositories, Combined(), deadline, emit)
            else:
                with tempfile.TemporaryDirectory(prefix="input-", dir=artifact) as temporary:
                    strategy = run.get("strategy_snapshot") or self.strategy()
                    if strategy["kind"] == "deep":
                        if strategy.get("context_mode") == "java":
                            from .java_context import JavaContext
                            try:
                                context = JavaContext(self.store.root, self.repositories).build(change, Combined(), deadline)
                            except Cancelled:
                                raise
                            except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as exc:
                                context = {"status": "unavailable", "sides": {}, "limitations": [
                                    "Java 索引不可用，已降级为文本检索：" + self.redact(str(exc))[:500]]}
                            config = {**config, "_context_index": context}
                            emit({"type": "java_context", "status": context["status"], "limitations": context["limitations"]})
                        def progress(value):
                            safe = json.loads(self.redact(json.dumps(value, ensure_ascii=False)))
                            self.store.update("runs", run_id, safe)
                        result = run_deep(config, strategy, change, self.repositories, Path(temporary),
                                          artifact, Combined(), deadline, emit, progress)
                    else:
                        result = run_cli(config, change, self.repositories, Path(temporary),
                                         artifact, Combined(), deadline, emit)
            safe_raw = self.redact(result["raw"])
            (artifact / "result.txt").write_text(safe_raw, encoding="utf-8")
            findings, summary = parse_findings(safe_raw)
            for finding in findings:
                self.repositories.validate_finding(change, finding)
            usage = result["usage"]
            input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
            output_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0
            cost = usage.get("reported_cost_usd")
            if cost is None and config["input_price_per_million"] is not None and config["output_price_per_million"] is not None:
                cost = (input_tokens * config["input_price_per_million"] +
                        output_tokens * config["output_price_per_million"]) / 1000000
            completed = {
                "status": "succeeded", "findings": findings, "summary": summary, "change_summary": parse_json(safe_raw).get("change_summary", "")[:20000], "usage": usage,
                "input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": cost,
                "context_access": result.get("context_access")
            }
            # Publish the terminal state only after annotation candidates are available.
            # Platform.state takes the same lock so polling observes one consistent snapshot.
            with self.store.lock:
                if run["purpose"] == "annotation":
                    self.datasets.add_candidates({**run, **completed})
                run = self.store.update("runs", run_id, completed)
        except Cancelled:
            self.store.update("runs", run_id, {"status": "cancelled", "error": "运行已取消"})
        except TimeoutError as exc:
            self.store.update("runs", run_id, {"status": "timed_out", "error": self.redact(str(exc))[:3000] or "运行超过时间预算"})
        except Exception as exc:
            message = self.redact(str(exc))[:3000]
            emit({"type": "error", "error": message, "error_type": type(exc).__name__})
            self.store.update("runs", run_id, {"status": "failed", "error": message})
        finally:
            self.store.update("runs", run_id, {"finished_at": now(),
                                            "duration_seconds": round(time.monotonic()-started, 3)})
            with self.events_lock:
                self.events.pop(run_id, None)
        return self.store.get("runs", run_id)

    def cancel(self, run_id):
        run = self.store.get("runs", run_id)
        require(run["status"] in ("queued", "running"), "该运行已经结束")
        self.event_for(run_id).set()
        return self.store.update("runs", run_id, {"cancel_requested": True})

    def retry(self, run_id):
        old = self.store.get("runs", run_id)
        return self.create_run({"change_id": old["change_id"], "reviewer_version_id": old["reviewer_version_id"],
                                "purpose": old["purpose"], "timeout_seconds": old["timeout_seconds"],
                                "knowledge_version_id": (old.get("knowledge_snapshot") or {}).get("id"),
                                "parent_run_id": old["id"]},
                               reviewer_snapshot=old.get("reviewer_snapshot"),
                               strategy_snapshot=old.get("strategy_snapshot") or self.strategy())

    def artifacts_for(self, run_id):
        self.store.get("runs", run_id)
        root = self.artifacts / run_id
        value = {}
        names = ["trace.jsonl", "result.txt", "stdout.log", "stderr.log", "snapshot-tools.jsonl"]
        for stage in ("understand", "discover", "verify", "consolidate"):
            names.extend(f"stages/{stage}/{name}" for name in ("answer.json", "stdout.log", "stderr.log", "snapshot-tools.jsonl"))
        for name in names:
            path = root / name
            if path.is_file():
                with path.open("rb") as source:
                    raw = source.read(512000)
                value[name] = self.redact(raw.decode("utf-8", "replace"))
        return value

    def close(self):
        with self.events_lock:
            for event in self.events.values():
                event.set()
        self.pool.shutdown(wait=True, cancel_futures=True)
