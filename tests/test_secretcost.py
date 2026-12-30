import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from secretcost import options  # noqa: E402


def by_name(rows, text):
    return next(row for row in rows if text in row["option"])


def test_article_example():
    rows = options(values=12, fetches=2_000_000, peak=30)
    assert by_name(rows, "default throughput")["total"] == 0
    assert round(by_name(rows, "higher throughput")["total"], 2) == 120.00
    assert round(by_name(rows, "advanced")["total"], 2) == 120.60
    assert round(by_name(rows, "one secret per value")["total"], 2) == 124.80
    assert round(by_name(rows, "one JSON secret")["total"], 2) == 10.40


def test_peak_rate_uses_batches_of_ten():
    rows = options(values=12, fetches=1, peak=30)
    default = by_name(rows, "default throughput")
    assert default["calls_per_fetch"] == 2
    assert default["peak_calls_per_second"] == 60
    assert default["over_limit"] is True
    assert by_name(rows, "one JSON secret")["over_limit"] is False
