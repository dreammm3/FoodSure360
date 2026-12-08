"""Versioned Rule Engine — deterministic, no LLM in the compliance decision
path. Rules live as structured JSON so historical findings stay reproducible.
"""
import json
from pathlib import Path

# services/rules_engine.py -> backend/ -> legal-metrology/ -> rules/categories/
RULES_DIR = Path(__file__).resolve().parents[2] / "rules" / "categories"


try:
    from backend.models.schemas import RuleEvaluationResult
except ImportError:
    from models.schemas import RuleEvaluationResult


def load_rules(category: str, rules_dir: Path = None) -> dict:
    target_dir = rules_dir if rules_dir is not None else RULES_DIR
    path = target_dir / f"{category.lower()}.json"
    if not path.exists():
        return {"version": None, "rules": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def evaluate_rules(category: str, coverage: dict, measurements: list, rules_dir: Path = None) -> dict:
    ruleset = load_rules(category, rules_dir)
    findings = []
    has_conflict = any(v == "CONFLICT" for v in coverage.values())
    has_missing = any(v in ("MISSING", "UNCLEAR") for v in coverage.values())
    has_non_compliance = False

    for rule in ruleset.get("rules", []):
        field = rule["evidence_required"]
        status_for_field = coverage.get(field, "NOT_APPLICABLE")

        if status_for_field == "NOT_APPLICABLE":
            continue
        if status_for_field in ("MISSING", "UNCLEAR", "CONFLICT"):
            findings.append({
                "rule_id": rule["rule_id"],
                "requirement": rule["requirement"],
                "status": "INCONCLUSIVE",
                "evidence_image_id": "",
                "explanation": f"Evidence for {field} is {status_for_field.lower()}.",
            })
            continue

        if status_for_field == "MANUALLY_CORRECTED":
            findings.append({
                "rule_id": rule["rule_id"],
                "requirement": rule["requirement"],
                "status": "INCONCLUSIVE",
                "evidence_image_id": "USER_CORRECTION",
                "explanation": f"Declaration for {field} was manually entered/corrected; retained in review status pending physical verification.",
            })
            continue

        threshold_field = rule.get("threshold_field")
        if threshold_field:
            m = next((m for m in measurements if m.get("field") == threshold_field), None)
            if m is None or m.get("status") == "INCONCLUSIVE":
                reason = m.get("reason", "No valid measurement available for this requirement.") if m else "No valid measurement available for this requirement."
                findings.append({
                    "rule_id": rule["rule_id"], "requirement": rule["requirement"],
                    "status": "INCONCLUSIVE", "evidence_image_id": "",
                    "explanation": f"Measurement inconclusive: {reason}",
                })
                continue
            from .measurement import evaluate_against_threshold
            result = evaluate_against_threshold(m["value"], m["uncertainty"], rule["threshold"])
            if result == "POTENTIAL_NON_COMPLIANCE":
                has_non_compliance = True
            findings.append({
                "rule_id": rule["rule_id"], "requirement": rule["requirement"],
                "status": result, "evidence_image_id": "",
                "explanation": f"Measured {m['value']}±{m['uncertainty']}{m['unit']} vs threshold {rule['threshold']}{m['unit']}.",
            })
        else:
            findings.append({
                "rule_id": rule["rule_id"], "requirement": rule["requirement"],
                "status": "COMPLIANT", "evidence_image_id": "",
                "explanation": f"{field} declaration found and present.",
            })

    has_inconclusive = any(f["status"] == "INCONCLUSIVE" for f in findings)
    has_non_compliance = any(f["status"] == "POTENTIAL_NON_COMPLIANCE" for f in findings)

    if has_non_compliance:
        verdict, reason = "POTENTIAL_NON_COMPLIANCE", "At least one requirement appears violated based on available evidence."
    elif has_inconclusive:
        verdict, reason = "INCONCLUSIVE", "One or more required declarations are missing, unclear, or conflicting."
    elif findings:
        verdict, reason = "COMPLIANT", "All applicable requirements satisfied by available evidence."
    else:
        verdict, reason = "INCONCLUSIVE", "No applicable rules were evaluated."

    passed_rules = sum(1 for f in findings if f["status"] == "COMPLIANT")
    failed_rules = sum(1 for f in findings if f["status"] == "POTENTIAL_NON_COMPLIANCE")
    inconclusive_rules = sum(1 for f in findings if f["status"] == "INCONCLUSIVE")
    summary = {
        "total_rules": len(findings),
        "passed_rules": passed_rules,
        "failed_rules": failed_rules,
        "inconclusive_rules": inconclusive_rules,
    }

    return {
        "rule_version": ruleset.get("version", "UNVERSIONED"),
        "findings": findings,
        "summary": summary,
        "verdict": verdict,
        "verdict_reason": reason,
    }


class RulesEngine:
    """Object-oriented interface for loading and evaluating versioned rules."""

    def __init__(self, rules_dir: Path | str | None = None):
        if rules_dir:
            p = Path(rules_dir)
            if (p / "categories").exists():
                self.rules_dir = p / "categories"
            else:
                self.rules_dir = p
        else:
            self.rules_dir = RULES_DIR

    def load_rules(self, category: str) -> dict:
        return load_rules(category, self.rules_dir)

    def evaluate(
        self,
        session_id: str = "default_session",
        category: str = "packaged_food",
        declarations: dict | None = None,
        coverage: dict | None = None,
        measurements: list | None = None,
    ) -> RuleEvaluationResult:
        if coverage is None:
            coverage = {}
            from .declarations import required_fields_for_category
            for req_field in required_fields_for_category(category):
                coverage[req_field] = "MISSING"

            if declarations:
                for k, v in declarations.items():
                    field_name = k.upper()
                    if hasattr(v, "state"):
                        coverage[field_name] = v.state
                    elif isinstance(v, dict):
                        coverage[field_name] = v.get("state", "FOUND")
                    elif v is not None:
                        coverage[field_name] = "FOUND"
                    else:
                        coverage[field_name] = "MISSING"

        measurements_list = measurements or []
        eval_dict = evaluate_rules(category, coverage, measurements_list, self.rules_dir)

        return RuleEvaluationResult(
            session_id=session_id,
            rule_version=eval_dict["rule_version"],
            findings=eval_dict["findings"],
            summary=eval_dict["summary"],
            verdict=eval_dict["verdict"],
            verdict_reason=eval_dict["verdict_reason"],
            coverage=coverage,
            measurements=measurements_list,
        )