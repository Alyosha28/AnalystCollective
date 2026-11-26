"""Verdict artifact manager with dynamic cross-model family verification."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Literal


VALID_VERDICTS = frozenset({"PASS", "PASS-WITH-NOTES", "REVISE", "BLOCK", "SKIPPED-TIER3", "UNVERIFIED"})
VALID_GATES = frozenset({"assumptions", "final"})
VALID_GATE_TYPES = frozenset({"A", "B"})
DISALLOWED_FAMILIES = frozenset({"", "unknown", "self", "same-family", "same_family", "codex-primary"})
KNOWN_MODEL_FAMILIES = {
    "claude": "anthropic",
    "anthropic": "anthropic",
    "codex": "openai",
    "gpt": "openai",
    "o1": "openai",
    "o3": "openai",
    "o4": "openai",
    "openai": "openai",
    "gemini": "google",
    "google": "google",
    "llama": "meta",
    "mistral": "mistral",
    "deepseek": "deepseek",
    "qwen": "alibaba",
}

FINAL_AUDIT_DIMENSIONS = (
    "structural_completeness",
    "input_defensibility",
    "internal_consistency",
    "accounting_integrity",
    "terminal_value_scrutiny",
    "uncertainty_handling",
    "bias_and_independence",
    "strategic_value_discipline",
)


def _infer_family(model: str) -> str:
    """Return the model family for a given model identifier string."""
    lower = str(model or "").lower()
    for key, family in KNOWN_MODEL_FAMILIES.items():
        if key in lower:
            return family
    return "unknown"


@dataclass(frozen=True)
class Verdict:
    """Immutable record of a gate verdict, possibly from a cross-model reviewer."""

    gate: str
    type: Literal["A", "B"]
    reviewer_model: str
    reviewer_family: str
    timestamp: str
    overall_verdict: Literal["PASS", "PASS-WITH-NOTES", "REVISE", "BLOCK", "SKIPPED-TIER3", "UNVERIFIED"]
    dimensions: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""
    is_cross_model: bool = False
    critical_count: int = 0
    high_count: int = 0
    author_family: str = ""
    unverified: bool = False

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Verdict":
        """Construct a Verdict from a plain dictionary."""
        reviewer_model = str(data.get("reviewer_model", ""))
        reviewer_family = str(data.get("reviewer_family") or _infer_family(reviewer_model))
        overall = str(data["overall_verdict"]).upper()
        return cls(
            gate=str(data["gate"]),
            type=data.get("type", "B"),
            reviewer_model=reviewer_model,
            reviewer_family=reviewer_family,
            timestamp=str(data.get("timestamp") or datetime.now(timezone.utc).isoformat()),
            overall_verdict=overall,  # type: ignore[arg-type]
            dimensions=data.get("dimensions") or {},
            notes=str(data.get("notes", "")),
            is_cross_model=bool(data.get("is_cross_model", False)),
            critical_count=int(data.get("critical_count", 0)),
            high_count=int(data.get("high_count", 0)),
            author_family=str(data.get("author_family", "")),
            unverified=bool(data.get("unverified", overall in {"UNVERIFIED", "SKIPPED-TIER3"})),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Return a plain dictionary suitable for JSON serialization."""
        return asdict(self)


def save_verdict(verdict: Verdict, path: Path | str) -> Path:
    """Serialize *verdict* to *path* as JSON and return the resolved Path."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return out.resolve()


def load_verdict(path: Path | str) -> Verdict:
    """Deserialize a Verdict from a JSON file at *path*."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return Verdict.from_dict(raw)


def is_same_family_safe(verdicts: list[Verdict], *, author_family: str) -> bool:
    """Return True iff every Type-B verdict comes from a distinct reviewer family vs *author_family*."""
    type_b_verdicts = [v for v in verdicts if v.type == "B"]
    if not type_b_verdicts:
        return True
    norm_author = author_family.strip().lower()
    if not norm_author:
        raise ValueError("author_family must be a non-empty string")
    for verdict in type_b_verdicts:
        norm_reviewer = verdict.reviewer_family.strip().lower()
        if norm_reviewer in DISALLOWED_FAMILIES:
            return False
        if norm_reviewer == norm_author:
            return False
        if verdict.overall_verdict in {"UNVERIFIED", "SKIPPED-TIER3"} or verdict.unverified:
            return False
    return True


def validate_and_record_verdict(
    verdict_path: Path | str | None,
    dest_path: Path | str,
    *,
    gate: str,
    author_family: str,
    unverified: bool = False,
    notes: str = "",
) -> Verdict:
    """Validate a Type-B verdict against *author_family* (or record an explicit unverified draft) and save to *dest_path*."""
    if gate not in VALID_GATES:
        raise ValueError(f"Invalid gate {gate!r}; expected one of {sorted(VALID_GATES)}")
    norm_author = (author_family or "").strip().lower()
    if not norm_author or norm_author in {"unknown"}:
        raise ValueError("author_family must be a non-empty model family name (e.g. 'anthropic', 'openai', 'google')")

    if unverified:
        raw: dict[str, Any] = {}
        if verdict_path is not None and Path(verdict_path).is_file():
            raw = json.loads(Path(verdict_path).read_text(encoding="utf-8"))
        dimensions = raw.get("dimensions")
        if not isinstance(dimensions, dict) or (gate == "final" and len(dimensions) != 8):
            dimensions = (
                {dim: {"score": "UNVERIFIED", "evidence": "Unverified internal draft"} for dim in FINAL_AUDIT_DIMENSIONS}
                if gate == "final"
                else {}
            )
        verdict = Verdict(
            gate=gate,
            type="B",
            reviewer_model=str(raw.get("reviewer_model") or "internal-unverified-draft"),
            reviewer_family=str(raw.get("reviewer_family") or norm_author),
            timestamp=str(raw.get("timestamp") or datetime.now(timezone.utc).isoformat()),
            overall_verdict="UNVERIFIED",
            dimensions=dimensions,
            notes=notes or str(raw.get("notes") or "Explicitly recorded as UNVERIFIED internal draft without independent Type-B review."),
            is_cross_model=False,
            critical_count=int(raw.get("critical_count", 0)),
            high_count=int(raw.get("high_count", 0)),
            author_family=norm_author,
            unverified=True,
        )
        save_verdict(verdict, dest_path)
        return verdict

    if verdict_path is None:
        raise ValueError("verdict_path is required unless unverified=True")
    src = Path(verdict_path)
    if not src.is_file():
        raise FileNotFoundError(f"Verdict file not found: {src}")

    raw = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Verdict JSON root must be an object")

    raw_gate = raw.get("gate")
    if isinstance(raw_gate, str) and raw_gate in VALID_GATES and raw_gate != gate:
        raise ValueError(f"Verdict gate {raw_gate!r} does not match requested gate {gate!r}")

    overall = str(raw.get("overall_verdict", "")).upper()
    if overall not in {"PASS", "PASS-WITH-NOTES", "REVISE", "BLOCK"}:
        raise ValueError(
            f"overall_verdict {overall!r} is invalid for verified recording; use --unverified for internal drafts"
        )

    reviewer_model = str(raw.get("reviewer_model") or "").strip()
    reviewer_family = str(raw.get("reviewer_family") or _infer_family(reviewer_model)).strip()
    norm_reviewer = reviewer_family.lower()

    if norm_reviewer in DISALLOWED_FAMILIES:
        raise ValueError(f"Reviewer family {reviewer_family!r} is not independent; supply a valid non-author reviewer_family")
    if norm_reviewer == norm_author:
        raise ValueError(
            f"Same-family Type-B verdict rejected: reviewer_family={reviewer_family!r} matches author_family={author_family!r}. "
            "Use --unverified to record an internal unverified draft."
        )

    dimensions = raw.get("dimensions") if isinstance(raw.get("dimensions"), dict) else {}
    critical_count = int(raw.get("critical_count", 0))
    high_count = int(raw.get("high_count", 0))
    if critical_count < 0 or high_count < 0:
        raise ValueError("critical_count and high_count must be non-negative integers")

    verdict = Verdict(
        gate=gate,
        type="B",
        reviewer_model=reviewer_model or f"{reviewer_family}-reviewer",
        reviewer_family=reviewer_family,
        timestamp=str(raw.get("timestamp") or datetime.now(timezone.utc).isoformat()),
        overall_verdict=overall,  # type: ignore[arg-type]
        dimensions=dimensions,
        notes=notes or str(raw.get("notes", "")),
        is_cross_model=True,
        critical_count=critical_count,
        high_count=high_count,
        author_family=norm_author,
        unverified=False,
    )
    save_verdict(verdict, dest_path)
    return verdict


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Save or load a gate-verdict artifact for the equity-research-analyst pipeline."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    save_p = sub.add_parser("save", aliases=["--save"], help="Create a verdict artifact")
    save_p.add_argument("path", help="Output file path (JSON)")
    save_p.add_argument("--gate", required=True, help="Gate identifier, e.g. assumptions or final")
    save_p.add_argument("--type", default="B", choices=["A", "B"], help="Gate type")
    save_p.add_argument("--verdict", required=True, choices=sorted(VALID_VERDICTS), help="Overall verdict")
    save_p.add_argument("--reviewer", required=True, help="Model that issued the verdict")
    save_p.add_argument("--reviewer-family", default="", help="Reviewer model family override")
    save_p.add_argument("--author-family", default="", help="Author model family for independence check")
    save_p.add_argument("--notes", default="", help="Free-text notes")
    save_p.add_argument("--dimensions", default="{}", help="Dimensions JSON object")

    load_p = sub.add_parser("load", aliases=["--load"], help="Load and display a verdict artifact")
    load_p.add_argument("path", help="Input file path (JSON)")
    return parser


def _main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command in {"save", "--save"}:
        try:
            dimensions = json.loads(args.dimensions)
        except json.JSONDecodeError:
            print(f"ERROR: --dimensions must be valid JSON. Got: {args.dimensions}", file=sys.stderr)
            return 1
        family = args.reviewer_family.strip() or _infer_family(args.reviewer)
        is_cross = bool(args.author_family and family.lower() != args.author_family.strip().lower() and family.lower() not in DISALLOWED_FAMILIES)
        verdict = Verdict(
            gate=args.gate,
            type=args.type,
            reviewer_model=args.reviewer,
            reviewer_family=family,
            timestamp=datetime.now(timezone.utc).isoformat(),
            overall_verdict=args.verdict,
            dimensions=dimensions,
            notes=args.notes,
            is_cross_model=is_cross,
            author_family=args.author_family,
            unverified=args.verdict in {"UNVERIFIED", "SKIPPED-TIER3"},
        )
        out = save_verdict(verdict, args.path)
        print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))
        print(f"\nSaved to: {out}")
        return 0
    verdict = load_verdict(args.path)
    print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
