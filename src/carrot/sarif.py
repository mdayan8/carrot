"""SARIF 2.1.0 output, so findings show up in GitHub code scanning and other tools."""
from __future__ import annotations

from . import __version__
from .review import Finding

LEVELS = {"blocker": "error", "major": "error", "minor": "warning", "nit": "note"}
SCORES = {"blocker": "9.5", "major": "7.5", "minor": "4.0", "nit": "1.0"}


def to_sarif(findings: list[Finding]) -> dict:
    rules = {}
    results = []
    for f in findings:
        rule_id = f"carrot/{f.severity}"
        rules.setdefault(rule_id, {
            "id": rule_id,
            "name": f"Carrot {f.severity} finding",
            "shortDescription": {"text": f"{f.severity} issue found by Carrot"},
            "properties": {"security-severity": SCORES[f.severity]},
        })
        results.append({
            "ruleId": rule_id,
            "level": LEVELS[f.severity],
            "message": {"text": f"{f.title}: {f.comment}"},
            "partialFingerprints": {"carrot/v1": f.fingerprint},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": f.file},
                "region": {"startLine": f.line}}}],
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{"tool": {"driver": {
            "name": "Carrot", "version": __version__,
            "informationUri": "https://github.com/mdayan8/carrot",
            "rules": list(rules.values())}}, "results": results}],
    }
