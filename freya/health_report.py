"""Phase 9 health model.

Vocabulary (public):
  * Overall/component status: HEALTHY, DEGRADED, BLOCKED, UNKNOWN
  * Finding severity:        INFO, WARNING, ERROR, CRITICAL   (separate concept)

Mapping severity -> component status (known historical residue never counts):
  CRITICAL -> BLOCKED;  ERROR/WARNING -> DEGRADED;  INFO -> no effect;
  component could not be evaluated -> UNKNOWN.

Overall precedence: BLOCKED > UNKNOWN > DEGRADED > HEALTHY. UNKNOWN outranks
DEGRADED on purpose: the report must never claim a state it could not verify.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Status(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


class Severity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


SEVERITY_RANK = {"INFO": 0, "WARNING": 1, "ERROR": 2, "CRITICAL": 3}

_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization)\b(\s*[=:]\s*)\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
]


def redact(value: Any) -> Any:
    """Recursively redact secret-looking material from evidence."""
    if isinstance(value, str):
        out = value
        out = _SECRET_PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
        out = _SECRET_PATTERNS[1].sub("Bearer [REDACTED]", out)
        out = _SECRET_PATTERNS[2].sub("[REDACTED]", out)
        return out
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


@dataclass
class Finding:
    component: str
    category: str
    severity: str
    summary: str
    entity: Optional[str] = None
    canonical_path: Optional[str] = None
    transaction_id: Optional[str] = None
    current_state: Optional[str] = None
    observed_state: Optional[str] = None
    subject: str = ""  # extra identity key when one tx has several findings
    evidence: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)
    temporal_classification: str = "observed/current"
    confidence: str = "high"
    recommended_action: str = ""
    repair_permitted: bool = False
    escalation_required: bool = False
    known_residue: bool = False

    def __post_init__(self) -> None:
        self.severity = Severity(self.severity).value
        self.evidence = redact(self.evidence)
        self.summary = redact(self.summary)

    @property
    def finding_id(self) -> str:
        """Deterministic: same finding identity + state => same id."""
        key = json.dumps(
            [self.component, self.category, self.transaction_id, self.canonical_path,
             self.subject, self.current_state, self.observed_state],
            sort_keys=True, separators=(",", ":"),
        )
        return "F9A-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id, "component": self.component,
            "category": self.category, "severity": self.severity, "summary": self.summary,
            "entity": self.entity, "canonical_path": self.canonical_path,
            "transaction_id": self.transaction_id, "current_state": self.current_state,
            "observed_state": self.observed_state, "evidence": self.evidence,
            "provenance": self.provenance,
            "temporal_classification": self.temporal_classification,
            "confidence": self.confidence, "recommended_action": self.recommended_action,
            "repair_permitted": self.repair_permitted,
            "escalation_required": self.escalation_required,
            "known_residue": self.known_residue,
        }

    def sort_key(self):
        return (-SEVERITY_RANK[self.severity], self.component, self.category, self.finding_id)


@dataclass
class ComponentStatus:
    name: str
    status: str
    findings: List[Finding] = field(default_factory=list)
    evidence: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name, "status": self.status, "error": self.error,
            "evidence": redact(self.evidence),
            "findings": [f.to_dict() for f in sorted(self.findings, key=Finding.sort_key)],
        }


def component_status(findings: List[Finding], error: Optional[str] = None) -> str:
    if error:
        return Status.UNKNOWN.value
    active = [f for f in findings if not f.known_residue]
    if any(f.severity == "CRITICAL" for f in active):
        return Status.BLOCKED.value
    if any(f.severity in ("ERROR", "WARNING") for f in active):
        return Status.DEGRADED.value
    return Status.HEALTHY.value


def overall_status(statuses: List[str]) -> str:
    for s in (Status.BLOCKED, Status.UNKNOWN, Status.DEGRADED):
        if s.value in statuses:
            return s.value
    return Status.HEALTHY.value


@dataclass
class HealthReport:
    timestamp: float
    components: Dict[str, ComponentStatus] = field(default_factory=dict)

    def add(self, comp: ComponentStatus) -> None:
        self.components[comp.name] = comp

    @property
    def findings(self) -> List[Finding]:
        out: List[Finding] = []
        for c in self.components.values():
            out.extend(c.findings)
        return sorted(out, key=Finding.sort_key)

    @property
    def overall_status(self) -> str:
        return overall_status([c.status for c in self.components.values()])

    @property
    def blocking_issues(self) -> List[str]:
        return [f"{f.category}: {f.summary}" for f in self.findings
                if f.severity == "CRITICAL" and not f.known_residue]

    @property
    def warnings(self) -> List[str]:
        return [f"{f.category}: {f.summary}" for f in self.findings
                if f.severity in ("WARNING", "ERROR") and not f.known_residue]

    @property
    def recommended_action(self) -> str:
        s = self.overall_status
        if s == "HEALTHY":
            return "none"
        if s == "BLOCKED":
            return "stop; inspect blocking issues before any APPLY"
        if s == "UNKNOWN":
            return "a component could not be evaluated; resolve the cause before relying on this report"
        return "review warnings; no automatic repair is permitted"

    def to_dict(self, include_timestamp: bool = True) -> Dict[str, Any]:
        d = {
            "overall_status": self.overall_status,
            "components": {n: self.components[n].to_dict() for n in sorted(self.components)},
            "blocking_issues": self.blocking_issues,
            "warnings": self.warnings,
            "known_residue_count": sum(1 for f in self.findings if f.known_residue),
            "recommended_action": self.recommended_action,
        }
        if include_timestamp:
            d["timestamp"] = self.timestamp
        return d

    def to_json(self, include_timestamp: bool = True) -> str:
        return json.dumps(self.to_dict(include_timestamp), sort_keys=True, indent=2)
