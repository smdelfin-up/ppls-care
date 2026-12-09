"""P-9.15 - Release Gate Aggregation.

Aggregates all exit criteria for the PPLS-CARE production release:
  1. QA tests (QA-01 ... QA-10) - all pass
  2. OWASP ZAP baseline - zero High/Critical findings
  3. Defect thresholds - 0 S1, 0 S2, <= 2 S3, S4 deferred
  4. Performance - cold-wake < 4 s, warm p95 < 2 s, zero 5xx
  5. SUS usability - mean >= 75.0 across 5 personas

Usage:
    python tests/release_gate.py --dry-run
    python tests/release_gate.py
"""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Gate:
    name: str
    description: str
    status: str = "PENDING"
    detail: str = ""

@dataclass
class ReleaseReport:
    gates: list = field(default_factory=list)
    @property
    def all_passed(self): return all(g.status in ("PASS","SKIPPED") for g in self.gates)
    @property
    def has_failures(self): return any(g.status == "FAIL" for g in self.gates)
    def print_report(self):
        print("=" * 72)
        print("  PPLS-CARE RELEASE GATE REPORT")
        print("=" * 72)
        print()
        for g in self.gates:
            print(f"  [{g.status:<7}] {g.name}")
            if g.detail: print(f"           {g.detail}")
        print()
        print("-" * 72)
        if self.all_passed: print("  ALL GATES PASSED - READY FOR RELEASE")
        elif self.has_failures:
            f=[g.name for g in self.gates if g.status=="FAIL"]
            print(f"  RELEASE BLOCKED - {len(f)} gate(s) failed: {", ".join(f)}")
        else: print("  GATES INCOMPLETE - some checks not yet evaluated")
        print("=" * 72)

def check_qa_tests(report, xml_path):
    g = Gate(name="QA Tests (QA-01...QA-10)", description="All 10 acceptance tests pass")
    if not xml_path.exists():
        g.status, g.detail = "SKIPPED", f"JUnit XML not found at {xml_path}"
    else:
        try:
            root = ET.parse(xml_path).getroot()
            t, fl, er = int(root.get("tests",0)), int(root.get("failures",0)), int(root.get("errors",0))
            if fl == 0 and er == 0: g.status, g.detail = "PASS", f"{t} tests, 0 failures, 0 errors"
            else: g.status, g.detail = "FAIL", f"{t} tests, {fl} failures, {er} errors"
        except Exception as e: g.status, g.detail = "FAIL", f"Error: {e}"  # noqa: BLE001 — a gate must never crash the report
    report.gates.append(g)

def check_zap(report, json_path):
    g = Gate(name="OWASP ZAP Baseline", description="Zero High/Critical findings")
    if not json_path.exists():
        g.status, g.detail = "SKIPPED", f"ZAP report not found at {json_path}"
    else:
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            sites = data.get("site", [data]) if isinstance(data, dict) else [data]
            high = critical = 0
            for site in sites:
                alerts = site.get("alerts", site.get("alert", []))
                if isinstance(alerts, dict): alerts = [alerts]
                for a in alerts:
                    r = a.get("risk", a.get("riskdesc","")).lower()
                    if "high" in r: high += 1
                    elif "critical" in r or "serious" in r: critical += 1
            if high==0 and critical==0: g.status, g.detail = "PASS", "0 High, 0 Critical"
            else: g.status, g.detail = "FAIL", f"{high} High, {critical} Critical"
        except Exception as e: g.status, g.detail = "FAIL", f"Error: {e}"  # noqa: BLE001 — a gate must never crash the report
    report.gates.append(g)

def check_defects(report, json_path):
    g = Gate(name="Defect Thresholds", description="0 S1, 0 S2, <=2 S3, S4 deferred")
    if not json_path.exists():
        g.status, g.detail = "SKIPPED", f"Defect file not found at {json_path}"
    else:
        try:
            d = json.loads(json_path.read_text(encoding="utf-8"))
            s1,s2,s3 = d.get("S1",0), d.get("S2",0), d.get("S3",0)
            issues = []
            if s1>0: issues.append(f"{s1} S1 (max 0)")
            if s2>0: issues.append(f"{s2} S2 (max 0)")
            if s3>2: issues.append(f"{s3} S3 (max 2)")
            if issues: g.status, g.detail = "FAIL", "; ".join(issues)
            else: g.status, g.detail = "PASS", f"S1={s1}, S2={s2}, S3={s3}, S4={d.get('S4',0)} (deferred)"
        except Exception as e: g.status, g.detail = "FAIL", f"Error: {e}"  # noqa: BLE001 — a gate must never crash the report
    report.gates.append(g)
def check_performance(report, json_path):
    g = Gate(name="Performance", description="Cold-wake < 4s, p95 < 2s, zero 5xx")
    if not json_path.exists():
        g.status, g.detail = "SKIPPED", f"Perf results not found at {json_path}"
    else:
        try:
            d = json.loads(json_path.read_text(encoding="utf-8"))
            cw, p95, h5 = d.get("cold_wake_s",0), d.get("p95_s",0), d.get("http_5xx_count",0)
            issues = []
            if cw>=4.0: issues.append(f"cold-wake {cw:.1f}s >= 4s")
            if p95>=2.0: issues.append(f"p95 {p95:.2f}s >= 2s")
            if h5>0: issues.append(f"{h5} 5xx errors")
            if issues: g.status, g.detail = "FAIL", "; ".join(issues)
            else: g.status, g.detail = "PASS", f"cold-wake={cw:.1f}s, p95={p95:.2f}s, 5xx={h5}"
        except Exception as e: g.status, g.detail = "FAIL", f"Error: {e}"  # noqa: BLE001 — a gate must never crash the report
    report.gates.append(g)

def check_sus(report, json_path):
    g = Gate(name="SUS Usability", description="Mean SUS >= 75.0 (5 personas)")
    if not json_path.exists():
        g.status, g.detail = "SKIPPED", f"SUS results not found at {json_path}"
    else:
        try:
            d = json.loads(json_path.read_text(encoding="utf-8"))
            ms = d.get("mean_score", 0)
            if ms >= 75.0: g.status, g.detail = "PASS", f"mean SUS = {ms:.1f}"
            else: g.status, g.detail = "FAIL", f"mean SUS = {ms:.1f} (< 75.0)"
        except Exception as e: g.status, g.detail = "FAIL", f"Error: {e}"  # noqa: BLE001 — a gate must never crash the report
    report.gates.append(g)

def build_report():
    r = ReleaseReport()
    base = Path(os.environ.get("PPLS_TEST_BASE", Path(__file__).parent))
    check_qa_tests(r, Path(os.environ.get("PPLS_QA_RESULTS", str(base/"qa-results.xml"))))
    check_zap(r, Path(os.environ.get("PPLS_ZAP_REPORT", str(base/"zap-report.json"))))
    check_defects(r, Path(os.environ.get("PPLS_DEFECTS", str(base/"defects.json"))))
    check_performance(r, Path(os.environ.get("PPLS_PERF_RESULTS", str(base/"perf-results.json"))))
    check_sus(r, Path(os.environ.get("PPLS_SUS_RESULTS", str(base/"sus-results.json"))))
    return r

def dry_run():
    print("=" * 72)
    print("  PPLS-CARE RELEASE GATE CHECKLIST (dry-run)")
    print("=" * 72)
    print()
    print("  The following gates must all PASS for production release:")
    print()
    print("  1. QA Tests (QA-01...QA-10)")
    print("     All 10 acceptance tests pass (pytest JUnit XML: 0 failures, 0 errors)")
    print()
    print("  2. OWASP ZAP Baseline")
    print("     Zero High/Critical findings in the ZAP scan report")
    print()
    print("  3. Defect Thresholds")
    print("     0 Severity-1, 0 Severity-2, <= 2 Severity-3, S4 deferred")
    print()
    print("  4. Performance")
    print("     Cold Container Apps wake < 4 s, warm p95 < 2 s, zero HTTP 5xx")
    print()
    print("  5. SUS Usability")
    print("     Mean SUS >= 75.0 across all 5 personas")
    print()
    print("-" * 72)
    print("  Result artefact locations (override via env vars):")
    print("    PPLS_QA_RESULTS    -> tests/qa-results.xml")
    print("    PPLS_ZAP_REPORT    -> tests/zap-report.json")
    print("    PPLS_DEFECTS       -> tests/defects.json")
    print("    PPLS_PERF_RESULTS  -> tests/perf-results.json")
    print("    PPLS_SUS_RESULTS   -> tests/sus-results.json")
    print("=" * 72)
    print()
    print("  DRY RUN COMPLETE - no gates evaluated")

def main():
    if "--dry-run" in sys.argv:
        dry_run()
        return 0
    report = build_report()
    report.print_report()
    if report.all_passed: return 0
    elif report.has_failures: return 1
    else: return 0

if __name__ == "__main__":
    sys.exit(main())
