"""Dataset curation owns labels and frozen releases, never Reviewer execution."""
from __future__ import annotations
import copy
import re
import unicodedata
from .change_service import ChangeService
from .domain import DomainError, digest, fingerprint, normalize_finding, now, require, text, uid

def duplicate_key(finding):
    # Ignore presentation and supporting metadata, but keep code punctuation/case.
    def normalized(value):
        return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value).replace("`", "")).strip()
    return (finding["path"], finding["side"], finding["category"],
            normalized(finding["title"]), normalized(finding["description"]))


def same_candidate(finding, candidate):
    variants = [candidate["original_finding"], *candidate.get("duplicate_variants", [])]
    return any(duplicate_key(finding) == duplicate_key(old) and
               finding["start_line"] <= old["end_line"] and old["start_line"] <= finding["end_line"]
               for old in variants)


class DatasetEngine:
    def __init__(self, store, repositories, changes=None):
        self.store, self.repositories = store, repositories
        self.changes = changes if changes is not None else ChangeService(store, repositories)

    def import_sample(self, payload):
        change = self.changes.import_change(payload)
        return self.create_sample(change["id"])

    def create_sample(self, change_id):
        with self.store.lock:
            change = self.store.get("changes", change_id)
            existing = next((sample for sample in self.store.list("samples")
                             if sample["change_id"] == change_id), None)
            if existing is not None:
                return existing
            return self.store.put("samples", {
                "id": uid("sample"), "change_id": change["id"], "title": change["title"],
                "status": "draft", "revision": 0, "candidates": [], "scope_note": "",
                "coverage": "partial", "tags": [], "created_at": now()
            })

    def add_candidates(self, run):
        with self.store.lock:
            sample = next((s for s in self.store.list("samples") if s["change_id"] == run["change_id"]), None)
            require(sample is not None, "标注样本不存在")
            added = 0
            for finding in run["findings"]:
                old = next((c for c in sample["candidates"] if same_candidate(finding, c)), None)
                if old is not None:
                    if run["id"] not in old["source_run_ids"]:
                        old["source_run_ids"].append(run["id"])
                    continue
                excluded = next((entry["candidate"] for entry in sample.get("excluded_candidates", [])
                                 if same_candidate(finding, entry["candidate"])), None)
                if excluded is not None:
                    if run["id"] not in excluded["source_run_ids"]:
                        excluded["source_run_ids"].append(run["id"])
                    continue
                item = {"id": uid("candidate"), "original_finding": copy.deepcopy(finding),
                        "finding": copy.deepcopy(finding), "source": "ai",
                        "source_run_ids": [run["id"]], "status": "pending", "reason": "",
                        "revision_ids": []}
                sample["candidates"].append(item)
                added += 1
            if added:
                sample["status"] = "draft"
            sample["revision"] += 1
            return self.store.put("samples", sample)

    def merge_candidates(self, sample_id, payload):
        with self.store.lock:
            sample = self.store.get("samples", sample_id)
            require(payload.get("expected_revision") == sample["revision"], "样本已更新，请刷新后重试")
            source_id, target_id = payload.get("source_id"), payload.get("target_id")
            require(source_id != target_id, "不能合并到自身")
            source = next((c for c in sample["candidates"] if c["id"] == source_id), None)
            target = next((c for c in sample["candidates"] if c["id"] == target_id), None)
            require(source is not None and target is not None, "候选问题不存在或已合并")
            require(target["status"] == "confirmed", "只能合并到已确认的意见")
            require(source["finding"]["path"] == target["finding"]["path"] and
                    source["finding"]["side"] == target["finding"]["side"], "请选择同文件、同版本侧的重复问题")
            target.setdefault("merged_candidates", []).append({"candidate": copy.deepcopy(source), "merged_at": now()})
            variants = target.setdefault("duplicate_variants", [])
            variants.extend(copy.deepcopy([source["original_finding"], *source.get("duplicate_variants", [])]))
            target["source_run_ids"] = list(dict.fromkeys(target["source_run_ids"] + source["source_run_ids"]))
            sample["candidates"] = [c for c in sample["candidates"] if c["id"] != source_id]
            sample.update(status="draft", revision=sample["revision"]+1)
            return self.store.put("samples", sample)

    def delete_candidate(self, sample_id, payload):
        with self.store.lock:
            sample = self.store.get("samples", sample_id)
            require(payload.get("expected_revision") == sample["revision"], "样本已更新，请刷新后重试")
            candidate = next((c for c in sample["candidates"] if c["id"] == payload.get("candidate_id")), None)
            require(candidate is not None, "候选问题不存在或已删除")
            sample.setdefault("excluded_candidates", []).append({"candidate": copy.deepcopy(candidate), "deleted_at": now()})
            sample["candidates"] = [c for c in sample["candidates"] if c["id"] != candidate["id"]]
            sample.update(status="draft", revision=sample["revision"]+1)
            return self.store.put("samples", sample)

    def annotate(self, sample_id, payload):
        with self.store.lock:
            sample = self.store.get("samples", sample_id)
            if "expected_revision" in payload:
                require(payload["expected_revision"] == sample["revision"],
                        "样本已被其他操作更新，请刷新后重新提交")
            candidate_id = payload.get("candidate_id")
            status = payload.get("status", "confirmed")
            require(status in ("confirmed", "rejected", "uncertain", "pending"), "标注状态不合法")
            reason = payload.get("reason", "")
            require(isinstance(reason, str) and len(reason) <= 20000, "审核备注应为不超过 20000 字的文本")
            reason = reason.strip()
            change = self.store.get("changes", sample["change_id"])
            finding = self.repositories.validate_finding(change, normalize_finding(payload.get("finding", {})))
            item = next((c for c in sample["candidates"] if c["id"] == candidate_id), None)
            if candidate_id:
                require(item is not None, "候选问题不存在")
                finding["id"] = item["finding"]["id"]
            else:
                item = {"id": uid("candidate"), "original_finding": copy.deepcopy(finding),
                        "source": "human", "source_run_ids": [], "revision_ids": []}
                sample["candidates"].append(item)
            revision = self.store.put("annotation_revisions", {
                "id": uid("annotation"), "sample_id": sample_id, "candidate_id": item["id"],
                "finding": copy.deepcopy(finding), "status": status, "reason": reason,
                "actor": "local-user", "created_at": now()
            })
            item.update(finding=finding, status=status, reason=reason)
            item["revision_ids"].append(revision["id"])
            sample.update(status="draft", revision=sample["revision"]+1)
            return self.store.put("samples", sample)

    def mark_reviewed(self, sample_id, payload):
        with self.store.lock:
            sample = self.store.get("samples", sample_id)
            require(not any(c["status"] == "pending" for c in sample["candidates"]),
                    "仍有待处理的候选问题，请先确认、驳回或标记存疑")
            coverage = payload.get("coverage", "partial")
            require(coverage in ("partial", "reviewed_scope"), "覆盖程度不合法")
            note = payload.get("scope_note", "")
            require(isinstance(note, str) and len(note) <= 20000, "审核范围说明应为不超过 20000 字的文本")
            note = note.strip()
            if not note:
                counts = {status: sum(c["status"] == status for c in sample["candidates"])
                          for status in ("confirmed", "rejected", "uncertain")}
                note = (f"已处理当前 {len(sample['candidates'])} 条候选意见：确认 {counts['confirmed']} 条，"
                        f"驳回 {counts['rejected']} 条，存疑 {counts['uncertain']} 条。"
                        "本次仅记录候选意见的审核结果，不代表已全面检查代码或发现全部缺陷。")
                coverage = "partial"
            sample.update(status="reviewed", scope_note=note,
                          coverage=coverage, reviewed_at=now(), revision=sample["revision"]+1)
            if sample.get("benchmark"):
                sample["benchmark"]["human_review_status"] = "reviewed"
            return self.store.put("samples", sample)

    def import_benchmark(self, manifest):
        require(isinstance(manifest, dict) and manifest.get("schema_version") == 1, "基准清单版本不支持")
        cases = manifest.get("cases")
        require(isinstance(cases, list) and 0 < len(cases) <= 100, "基准清单应包含 1–100 个案例")
        groups = {}
        for case in cases:
            meta = case.get("benchmark", {})
            group = text(meta.get("root_cause_group"), "根因分组", 200)
            split = meta.get("split")
            require(split in ("development", "holdout"), "基准样本必须指定数据划分")
            require(group not in groups or groups[group] == split, "同根因不能跨开发集和保留集")
            groups[group] = split
            require(meta.get("role") in ("defect", "control"), "样本角色不合法")
        imported = []
        # Import is resumable: successful drafts remain if a later snapshot cannot be read.
        for case in cases:
            signature = digest(case)
            existing = next((s for s in self.store.list("samples") if s.get("benchmark_import_hash") == signature), None)
            if existing:
                imported.append(existing["id"])
                continue
            sample = self.import_sample(case)
            change = self.store.get("changes", sample["change_id"])
            candidates = []
            for raw in case.get("proposed_references", []):
                finding = self.repositories.validate_finding(change, normalize_finding(raw))
                candidates.append({"id": uid("candidate"), "original_finding": copy.deepcopy(finding),
                                   "finding": finding, "source": "benchmark_proposal", "source_run_ids": [],
                                   "status": "pending", "reason": "基准草稿，需人工核验；未自动确认为参考答案。", "revision_ids": []})
            metadata = {**case["benchmark"], "case_id": case.get("case_id"), "human_review_status": "pending"}
            self.store.update("samples", sample["id"], {"candidates": candidates, "benchmark": metadata,
                                                        "benchmark_import_hash": signature})
            imported.append(sample["id"])
        return {"sample_ids": imported, "status": "awaiting_human_review"}

    def freeze(self, payload):
        with self.store.lock:
            name = text(payload.get("name"), "数据集名称", 200)
            label = text(payload.get("version"), "版本号", 100)
            selected = payload.get("sample_ids")
            require(isinstance(selected, list) and selected and len(set(selected)) == len(selected),
                    "请选择至少一个样本，且不能重复")
            require(not any(v["name"] == name and v["version"] == label
                            for v in self.store.list("dataset_versions")), "该名称和版本号已存在")
            samples = []
            for key in selected:
                sample = self.store.get("samples", key)
                require(sample["status"] == "reviewed", "冻结前所有样本都必须完成审核")
                benchmark = sample.get("benchmark")
                if benchmark:
                    require(benchmark["split"] == payload.get("split", "development"), "基准样本的数据划分与冻结版本不一致")
                    for old in self.store.list("dataset_versions"):
                        require(not any(s.get("benchmark", {}).get("root_cause_group") == benchmark["root_cause_group"] and
                                        old["split"] != benchmark["split"] for s in old["samples"]), "同根因不能跨开发集和保留集")
                change = self.store.get("changes", sample["change_id"])
                for side in ("base", "head"):
                    meta = self.repositories.manifest(change["repository_id"], self.repositories.commit(change, side))
                    require(meta["sha256"] == change["snapshots"][side]["sha256"], "代码快照校验失败")
                samples.append({
                    "sample_id": sample["id"], "change_id": sample["change_id"], "title": sample["title"],
                    "annotation_revision": sample["revision"], "coverage": sample["coverage"],
                    "scope_note": sample["scope_note"], "annotations": copy.deepcopy(sample["candidates"]),
                    "benchmark": copy.deepcopy(benchmark) if benchmark else {},
                    "references": [copy.deepcopy(c["finding"]) for c in sample["candidates"]
                                   if c["status"] == "confirmed"]
                })
            value = {"id": uid("dataset"), "name": name, "version": label,
                     "split": payload.get("split", "development"), "samples": samples,
                     "description": str(payload.get("description", ""))[:10000], "created_at": now()}
            require(value["split"] in ("development", "holdout"), "数据划分不合法")
            value["content_hash"] = digest({"samples": samples, "split": value["split"]})
            return self.store.put("dataset_versions", value)

    def export_version(self, version_id):
        version = self.store.get("dataset_versions", version_id)
        return {**version, "schema_version": 1,
                "changes": [self.store.get("changes", s["change_id"]) for s in version["samples"]]}

    def propose(self, sample_id, payload):
        with self.store.lock:
            sample = self.store.get("samples", sample_id)
            evaluation = self.store.get("evaluations", payload.get("evaluation_id"))
            require(evaluation["change_id"] == sample["change_id"], "评分与样本的代码变更不一致")
            row = next((r for r in evaluation["rows"] if r["finding_id"] == payload.get("finding_id")), None)
            require(row is not None and row["decision"] == "novel_valid", "只有已裁决为有效新发现的问题可以送回数据集")
            finding = next(f for f in evaluation["findings"] if f["id"] == row["finding_id"])
            signature = fingerprint(finding)
            require(not any(fingerprint(c["original_finding"]) == signature for c in sample["candidates"]),
                    "该问题已在样本候选列表中")
            sample["candidates"].append({
                "id": uid("candidate"), "original_finding": copy.deepcopy(finding),
                "finding": copy.deepcopy(finding), "source": "evaluation",
                "source_run_ids": [evaluation["review_run_id"]],
                "source_evaluation_id": evaluation["id"],
                "status": "pending", "reason": "", "revision_ids": []
            })
            sample.update(status="draft", revision=sample["revision"]+1)
            return self.store.put("samples", sample)
