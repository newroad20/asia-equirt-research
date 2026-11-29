"""The public site shows % and reasoning only: no quantities, prices or average cost."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import build_site  # noqa: E402


def test_site_never_shows_quantities_or_prices(tmp_path):
    cols = ["ticker", "company", "status", "opened", "qty", "avg_cost", "last", "last_date", "return_pct", "kospi_pct",
            "vs_kospi_pp", "from_high_pct", "ma20", "ma60"]
    with (tmp_path / "positions.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerow(["000660.KS", "SK hynix", "holding", "2026-10-13", "7", "1444321", "1110987", "2026-11-27", "-23.1",
                    "-18.6", "-4.5", "-25.9", "1170954", "1444344"])
    page = build_site.build(tmp_path, theses={"000660.KS": {"thesis": "HBM"}})
    assert "-23.1%" in page and "SK hynix" in page and "HBM" in page
    for secret in ("1444321", "1,444,321", "1110987", "1,110,987", "1170954", "1444344", "7주", ">7<"):
        assert secret not in page
