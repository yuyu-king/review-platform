"""Paired differences on identical change/repeat pairs, never unmatched-as-false."""
from .evaluation import match_findings


def compare_groups(groups):
    comparisons = []
    for current in groups:
        previous_strategy = current["strategy_id"] if current.get("knowledge_by_repository") else (
            "deep-v1" if current["strategy_id"] == "deep-java-v1" else "baseline-v1")
        baseline = next((g for g in groups if g["reviewer_version_id"] == current["reviewer_version_id"] and
                         g["strategy_id"] == previous_strategy and not g.get("knowledge_by_repository")), None)
        if baseline is None:
            baseline = next((g for g in groups if g["reviewer_version_id"] == current["reviewer_version_id"] and
                             g["strategy_id"] == "baseline-v1"), None)
        if baseline is None or baseline is current:
            continue
        def pairs(group):
            evaluations = {e["review_run_id"]: e for e in group["evaluations"]}
            return {(r["change_id"], r.get("repeat_index", 0)): (r, evaluations[r["id"]])
                    for r in group["runs"] if r["id"] in evaluations}
        left, right = pairs(baseline), pairs(current)
        rows = []
        for key in sorted(left.keys() & right.keys()):
            before_run, before = left[key]
            after_run, after = right[key]
            hit = lambda ev: {r["reference_id"] for r in ev["rows"] if r["decision"] == "matched"}
            gained, lost = hit(after)-hit(before), hit(before)-hit(after)
            references = {r["id"]: r for r in after["references"]}
            # Conservative suggestions only: human must confirm whether rejected candidates were true defects.
            candidates = [{**c, "id": c["candidate_id"]} for c in after_run.get("candidate_findings", [])]
            removed = {v["candidate_id"] for v in after_run.get("verification_verdicts", []) if v["decision"] != "supported"}
            possible = [m for m in match_findings(candidates, after["references"])
                        if m["finding_id"] in removed and m["decision"] == "matched" and m["reference_id"] not in hit(after)]
            rows.append({"change_id": key[0], "repeat_index": key[1], "baseline_run_id": before_run["id"],
                         "run_id": after_run["id"], "gained_reference_ids": sorted(gained), "lost_reference_ids": sorted(lost),
                         "gained_references": [references[key] for key in sorted(gained)],
                         "lost_references": [references[key] for key in sorted(lost)],
                         "confirmed_false_findings": [f for f in after.get("findings", []) if any(
                             r["finding_id"] == f["id"] and r["decision"] == "confirmed_false" for r in after["rows"])],
                         "new_severe_misses": sorted(r for r in lost if references[r]["severity"] in ("high", "critical")),
                         "false_positive_count_delta": after["metrics"]["confirmed_false"]-before["metrics"]["confirmed_false"],
                         "unresolved": after["metrics"]["unresolved"], "possible_verifier_losses": possible,
                         "miss_diagnostics": after.get("miss_diagnostics", []),
                         "duration_delta_seconds": round(after_run.get("duration_seconds", 0)-before_run.get("duration_seconds", 0), 3)})
        comparisons.append({"baseline_variant_id": baseline["variant_id"], "variant_id": current["variant_id"],
                            "baseline_name": baseline.get("name", baseline["variant_id"]), "name": current.get("name", current["variant_id"]),
                            "paired_count": len(rows), "unpaired_count": len(left.keys() ^ right.keys()), "rows": rows})
    return comparisons
