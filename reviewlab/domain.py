"""Shared contracts. All coordinates refer to a recorded snapshot and side."""
from __future__ import annotations
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone

class DomainError(ValueError):
    pass

def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex[:16]

def now():
    return datetime.now(timezone.utc).isoformat()

def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()

def require(value, message):
    if not value:
        raise DomainError(message)

def safe_path(value):
    require(isinstance(value, str) and value.strip(), "文件路径不能为空")
    value = value.replace("\\", "/")
    require(not value.startswith("/") and ":" not in value and "\x00" not in value,
            "文件路径必须是仓库内的相对路径")
    require(all(p not in ("", ".", "..", ".git") for p in value.split("/")),
            "文件路径不能越过仓库范围")
    return value

def bounded_int(value, low, high, label):
    require(not isinstance(value, bool), label + "必须是整数")
    try:
        result = int(value)
    except (ValueError, TypeError):
        raise DomainError(label + "必须是整数")
    require(str(result) == str(value) or isinstance(value, int), label + "必须是整数")
    require(low <= result <= high, f"{label}应在 {low}–{high} 之间")
    return result

def text(value, label, limit=20000):
    require(isinstance(value, str) and value.strip(), label + "不能为空")
    require(len(value) <= limit, label + "过长")
    return value.strip()

FINDING_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "change_summary": {"type": "string", "description": "简体中文概述本次代码修改的行为及涉及的功能，不混入缺陷结论。"},
        "findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "path": {"type": "string"}, "side": {"type": "string", "enum": ["base", "head"]},
                "start_line": {"type": "integer"}, "end_line": {"type": "integer"},
                "title": {"type": "string"}, "description": {"type": "string"},
                "category": {"type": "string", "enum": ["correctness", "security", "performance", "maintainability"]},
                "severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
                "context_level": {"type": "string", "enum": ["diff", "file", "repo"]},
                "evidence": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"path": {"type": "string"}, "side": {"type": "string", "enum": ["base", "head"]},
                                   "start_line": {"type": "integer"}, "reason": {"type": "string"}},
                    "required": ["path", "side", "start_line", "reason"]}}
            },
            "required": ["path", "side", "start_line", "end_line", "title", "description",
                         "category", "severity", "context_level", "evidence"]}}
    },
    "required": ["summary", "change_summary", "findings"]
}

def normalize_finding(raw):
    require(isinstance(raw, dict), "Finding 必须是对象")
    result = {
        "id": uid("finding"), "path": safe_path(raw.get("path")),
        "side": raw.get("side", "head"),
        "start_line": bounded_int(raw.get("start_line", 1), 1, 10000000, "起始行"),
        "end_line": bounded_int(raw.get("end_line", raw.get("start_line", 1)), 1, 10000000, "结束行"),
        "title": text(raw.get("title"), "标题", 500),
        "description": text(raw.get("description"), "问题说明"),
        "category": raw.get("category", "correctness"),
        "severity": raw.get("severity", "medium"),
        "context_level": raw.get("context_level", "repo"), "evidence": []
    }
    require(result["side"] in ("base", "head"), "side 只能是 base 或 head")
    require(result["end_line"] >= result["start_line"], "结束行不能小于起始行")
    for field, choices in (
        ("category", ("correctness", "security", "performance", "maintainability")),
        ("severity", ("critical", "high", "medium", "low")),
        ("context_level", ("diff", "file", "repo"))
    ):
        require(result[field] in choices, field + "不合法")
    evidence = raw.get("evidence", [])
    require(isinstance(evidence, list) and len(evidence) <= 50, "证据最多 50 条")
    for item in evidence:
        require(isinstance(item, dict), "证据必须是对象")
        side = item.get("side", "head")
        require(side in ("base", "head"), "证据 side 不合法")
        result["evidence"].append({
            "path": safe_path(item.get("path")), "side": side,
            "start_line": bounded_int(item.get("start_line", 1), 1, 10000000, "证据行"),
            "reason": text(item.get("reason"), "证据说明")
        })
    for field in ("trigger", "impact", "change_relation", "verification_reason"):
        if field in raw:
            result[field] = text(raw[field], field)
    if "verification_status" in raw:
        require(raw["verification_status"] in ("source_supported", "reproduced", "not_verified"), "验证状态不合法")
        result["verification_status"] = raw["verification_status"]
    if "candidate_ids" in raw:
        require(isinstance(raw["candidate_ids"], list) and len(raw["candidate_ids"]) <= 10000, "候选引用不合法")
        result["candidate_ids"] = [text(value, "候选 ID", 200) for value in raw["candidate_ids"]]
    return result

def parse_json(raw):
    require(isinstance(raw, str), "模型未返回文本")
    value = raw.strip()
    if value.startswith("```"):
        value = re.sub(r"^\x60{3}(?:json)?\s*", "", value, flags=re.I)
        value = re.sub(r"\s*\x60{3}$", "", value)
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        raise DomainError("输出不是有效 JSON；原始输出已保留，请检查 Reviewer 的结构化输出能力")

def parse_findings(raw):
    payload = parse_json(raw) if isinstance(raw, str) else raw
    require(isinstance(payload, dict) and isinstance(payload.get("findings"), list),
            "输出必须包含 findings 数组；空结果须明确返回 []")
    require(isinstance(payload.get("change_summary", ""), str), "change_summary 必须为文本")
    require(len(payload["findings"]) <= 500, "单次最多 500 条 Finding")
    return [normalize_finding(item) for item in payload["findings"]], str(payload.get("summary", ""))[:20000]

def fingerprint(finding):
    return digest({k: v for k, v in finding.items() if k != "id"})
