"""Conservative issue matching, append-only adjudication, and honest metric denominators."""
from __future__ import annotations
import copy
import difflib
import re
from .domain import DomainError, digest, now, require, uid

RULE_VERSION = "exact-root-cause-v1"
DECISIONS = {"matched", "confirmed_false", "novel_valid", "unresolved", "out_of_scope", "duplicate"}

def normalized(value):
    return re.sub(r"[\W_]+", "", value.casefold())

def issue_key(finding):
    return (finding["path"], finding["side"], normalized(finding["title"]),
            normalized(finding["description"]))

def similarity(a, b):
    left = normalized(a["title"] + a["description"])
    right = normalized(b["title"] + b["description"])
    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()

def match_findings(findings, references):
    rows, used, seen = [], set(), {}
    for finding in findings:
        key = issue_key(finding)
        suggestions = []
        for reference in references:
            # Location is a ranking signal, never sufficient proof of the same issue.
            score = similarity(finding, reference)
            if finding["path"] == reference["path"]:
                score = min(1, score + 0.05)
            if score >= 0.3:
                suggestions.append({"reference_id": reference["id"], "score": round(score, 3)})
        suggestions.sort(key=lambda row: row["score"], reverse=True)
        row = {"finding_id": finding["id"], "decision": "unresolved", "reference_id": None,
               "reason": "", "source": "rule", "suggestions": suggestions[:5]}
        exact = next((r for r in references if issue_key(r) == key and r["id"] not in used), None)
        if key in seen:
            row.update(decision="duplicate", reason="与同一运行中的另一条 Finding 完全重复",
                       duplicate_of=seen[key])
        elif exact:
            row.update(decision="matched", reference_id=exact["id"],
                       reason="同一文件、版本侧、标题与问题说明完全一致")
            used.add(exact["id"])
        seen[key] = finding["id"]
        rows.append(row)
    return rows

def ratio(a, b):
    return round(a / b, 6) if b else None

def metrics(rows, references):
    counts = {d: sum(row["decision"] == d for row in rows) for d in DECISIONS}
    valid = counts["matched"] + counts["novel_valid"]
    decided = valid + counts["confirmed_false"] + counts["duplicate"]
    in_scope = len(rows) - counts["out_of_scope"]
    precision = ratio(valid, decided)
    recall = ratio(counts["matched"], len(references))
    f1 = (round(2 * precision * recall / (precision + recall), 6)
          if precision is not None and recall is not None and precision + recall else
          (0 if precision == 0 and recall is not None else None))
    matched_ids = {row["reference_id"] for row in rows if row["decision"] == "matched"}
    breakdown = {}
    for field in ("category", "severity", "context_level"):
        breakdown[field] = {}
        for value in sorted({r[field] for r in references}):
            subset = [r for r in references if r[field] == value]
            hit = sum(r["id"] in matched_ids for r in subset)
            breakdown[field][value] = {"matched": hit, "total": len(subset), "recall": ratio(hit, len(subset))}
    return {**counts, "reference_count": len(references), "finding_count": len(rows),
            "missed": len(references) - counts["matched"], "precision": precision, "recall": recall,
            "f1": f1, "adjudication_coverage": ratio(decided, in_scope),
            "provisional": counts["unresolved"] > 0, "breakdown": breakdown}

def create_evaluation(run, version, sample, judge=None, judge_info=None):
    require(run["status"] == "succeeded", "只能评测成功完成的 ReviewRun；执行失败须单独统计")
    references = copy.deepcopy(sample["references"])
    rows = match_findings(run["findings"], references)
    if judge is not None:
        valid_finding_ids = {f["id"] for f in run["findings"]}
        valid_reference_ids = {r["id"] for r in references}
        require(isinstance(judge, dict) and isinstance(judge.get("matches"), list),
                "Judge 输出必须包含 matches 数组")
        used_f, used_r = set(), set()
        edges = {}
        for item in judge["matches"]:
            fid, rid = item.get("finding_id"), item.get("reference_id")
            require(fid in valid_finding_ids and rid in valid_reference_ids, "Judge 引用了不存在的问题")
            require(fid not in used_f and rid not in used_r, "Judge 匹配必须一对一")
            used_f.add(fid)
            used_r.add(rid)
            edges[fid] = item
        # Judge replaces matching decisions; it never declares unmatched outputs false.
        for row in rows:
            row.update(decision="unresolved", reference_id=None, source="judge", reason="")
            if row["finding_id"] in edges:
                edge = edges[row["finding_id"]]
                row.update(decision="matched", reference_id=edge["reference_id"],
                           reason=str(edge.get("reason", ""))[:10000])
    return {
        "id": uid("eval"), "review_run_id": run["id"], "change_id": run["change_id"],
        "dataset_version_id": version["id"], "dataset_hash": version["content_hash"],
        "sample_id": sample["sample_id"], "reviewer_version_id": run["reviewer_version_id"],
        "references": references, "findings": copy.deepcopy(run["findings"]),
        "rows": rows, "metrics": metrics(rows, references), "rule_version": RULE_VERSION,
        "judge": judge_info, "parent_evaluation_id": None, "created_at": now()
    }

def adjudicate(evaluation, finding_id, decision, reference_id=None, reason="", actor="local-user"):
    require(decision in DECISIONS, "裁决类型不合法")
    require(isinstance(reason, str) and reason.strip(), "人工裁决需要填写理由")
    result = copy.deepcopy(evaluation)
    row = next((r for r in result["rows"] if r["finding_id"] == finding_id), None)
    require(row is not None, "Finding 不属于此评分")
    if decision == "matched":
        require(reference_id in {r["id"] for r in result["references"]}, "请选择有效的参考问题")
        require(not any(r["finding_id"] != finding_id and r["decision"] == "matched"
                        and r["reference_id"] == reference_id for r in result["rows"]),
                "参考问题已被另一条 Finding 命中；重复报告不能增加命中")
    else:
        reference_id = None
    row.update(decision=decision, reference_id=reference_id, reason=reason.strip(),
               source="human", actor=actor, decided_at=now())
    result.update(id=uid("eval"), parent_evaluation_id=evaluation["id"], created_at=now(),
                  metrics=metrics(result["rows"], result["references"]))
    if decision == "matched":
        result["miss_diagnostics"] = [d for d in result.get("miss_diagnostics", []) if d["reference_id"] != reference_id]
    return result

def aggregate(evaluations):
    totals = {key: 0 for key in ("matched", "novel_valid", "confirmed_false", "duplicate",
                                "unresolved", "out_of_scope", "reference_count", "finding_count", "missed")}
    for ev in evaluations:
        for key in totals:
            totals[key] += ev["metrics"][key]
    decided = totals["matched"] + totals["novel_valid"] + totals["confirmed_false"] + totals["duplicate"]
    totals["precision"] = ratio(totals["matched"] + totals["novel_valid"], decided)
    totals["recall"] = ratio(totals["matched"], totals["reference_count"])
    totals["adjudication_coverage"] = ratio(decided, totals["finding_count"] - totals["out_of_scope"])
    totals["provisional"] = totals["unresolved"] > 0
    p, r = totals["precision"], totals["recall"]
    totals["f1"] = (round(2*p*r/(p+r), 6) if p is not None and r is not None and p+r else (0 if p == 0 and r is not None else None))
    totals["breakdown"] = {}
    for field in ("category", "severity", "context_level"):
        result = totals["breakdown"][field] = {}
        for ev in evaluations:
            for key, value in ev["metrics"].get("breakdown", {}).get(field, {}).items():
                entry = result.setdefault(key, {"matched": 0, "total": 0})
                entry["matched"] += value["matched"]
                entry["total"] += value["total"]
        for value in result.values():
            value["recall"] = ratio(value["matched"], value["total"])
    return totals
