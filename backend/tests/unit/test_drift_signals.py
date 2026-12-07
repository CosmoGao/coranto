import pytest

from app.models.sources import JobRun, Source
from app.services.drift_service import Signal, _signal


@pytest.mark.parametrize(
    ("baseline", "counts", "signal"),
    [
        (0.69, [(1, 0), (1, 0)], None),
        (0.70, [(100, 35), (100, 35)], None),
        (0.70, [(100, 34), (100, 34)], Signal("parse_rate_drop", "warning")),
        (0.90, [(10, 4), (10, 4)], Signal("parse_rate_drop", "warning")),
        (0.90, [(10, 0), (10, 4)], Signal("parse_rate_drop", "critical")),
        (0.90, [(10, 0), (0, 0)], None),
        (0.90, [(10, 0)], None),
    ],
)
def test_parse_rate_thresholds(baseline, counts, signal):
    source = Source(source_type="rss", baseline_parse_rate=baseline)
    runs = [
        JobRun(
            items_matched=matched,
            items_parsed=parsed,
            parse_rate=parsed / matched if matched else 0,
        )
        for matched, parsed in counts
    ]
    assert _signal(source, 0, 0, runs) == signal
