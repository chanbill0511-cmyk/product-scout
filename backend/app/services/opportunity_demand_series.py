"""Display one archived US demand series at its original metric and grain."""

import re
from datetime import date

from pydantic import Field
from app.schemas.opportunity import RequestIdentity


class DemandSeriesWrite(RequestIdentity):
    import_id: str = Field(min_length=1, max_length=200)
    metric_id: str = Field(min_length=1, max_length=200)


def build_demand_series(evidence):
    metric = evidence["metric_snapshot"]
    report = evidence["import_snapshot"]
    same_metric = [row for row in report["available_metrics"] if all(
        row.get(key) == metric.get(key) for key in ("metric", "keyword", "unit", "source_type")
    )]
    report_month = date.fromisoformat(report["report_date"][:10])
    latest_month = report_month.year * 12 + report_month.month - 1
    periods = [f"{month // 12:04d}-{month % 12 + 1:02d}" for month in range(latest_month - 11, latest_month + 1)]
    by_period = {row["period"]: row for row in same_metric if row.get("period") in periods}
    aggregates = [row for row in same_metric if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", row.get("period") or "")]
    points = [{"period": period, "value": by_period.get(period, {}).get("value"),
               "source_row": by_period.get(period, {}).get("source_row")} for period in periods]
    return {"metric": metric["metric"], "unit": metric.get("unit"), "source_type": metric["source_type"],
            "source_reference": report.get("source_reference"), "report_date": report["report_date"],
            "import_id": evidence["import_id"], "metric_id": metric["metric_id"], "scope": evidence["scope"],
            "monthly": points if by_period else [], "coverage": len(by_period),
            "aggregates": aggregates[:20]}
