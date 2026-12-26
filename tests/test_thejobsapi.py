from unittest.mock import Mock

import pytest
import requests

from jobbot.sources import SkipSource, registry, thejobsapi


def page(jobs, cursor=None):
    response = Mock()
    response.json.return_value = {"jobs": jobs, "next_cursor": cursor}
    return response


LISTING = {
    "id": 123, "title": "Data Analyst", "organization": "Example",
    "url": "https://example.org/jobs/123", "remote": True,
    "locations": [{"label": "Austin, TX"}], "employment_types": ["INTERN"],
    "description_text": "Analyze sales data.", "posted_at": "2026-12-23T10:00:00Z",
    "salary": {"currency": "USD", "period": "HOUR", "min": 22, "max": 26},
}


def test_sample_requires_preview_and_never_uses_key(cfg, monkeypatch):
    session = Mock()
    monkeypatch.setenv("THEJOBSAPI_KEY", "unused")
    fetch = registry()["The Jobs API"]
    with pytest.raises(SkipSource):
        fetch(session, cfg)
    preview = {"sources": {"thejobsapi": {"enabled": True, "mode": "sample"}}}
    with pytest.raises(SkipSource):
        fetch(session, preview)
    session.get.assert_not_called()

    session.get.side_effect = [page([], "next"), page([LISTING])]
    (job,) = fetch(session, {**preview, "_dry_run": True})
    for call in session.get.call_args_list:
        assert call.args[0] == "https://api.thejobsapi.com/v1/demo/jobs"
        assert call.kwargs["headers"] == {}
    assert session.get.call_args.kwargs["params"]["cursor"] == "next"
    assert job.locations == ["Austin, TX (Remote)"]
    assert job.pay_label() == "$22–$26/hr"
    assert job.employment_type == "INTERN" and job.has_description
    assert job.source_id == "123" and job.posted_at.year == 2026


def test_weekly_ceiling_keeps_its_period_without_a_zero_floor():
    salary = {"currency": "USD", "period": "WEEK", "min": 0, "max": 1200}
    (job,) = thejobsapi.parse({"jobs": [dict(LISTING, salary=salary)]})
    assert job.pay_min is None and job.pay_max == 1200
    assert job.pay_period == "week" and job.hourly_pay() == 30
    assert job.pay_label() == "Up to $1,200/wk"


def test_account_search_is_explicit_and_bounded(monkeypatch):
    cfg = {"sources": {"thejobsapi": {"enabled": True, "mode": "account"}},
           "search": {"queries": ["data analyst", "finance intern"]}}
    session = Mock()
    monkeypatch.delenv("THEJOBSAPI_KEY", raising=False)
    with pytest.raises(SkipSource):
        thejobsapi.fetch(session, cfg)
    session.get.assert_not_called()

    monkeypatch.setenv("THEJOBSAPI_KEY", "test")
    session.get.side_effect = [page([LISTING], "cursor"), page([], "cursor")]
    (job,) = thejobsapi.fetch(session, cfg)
    first, second = session.get.call_args_list
    assert first.args[0] == "https://api.thejobsapi.com/v1/jobs"
    assert first.kwargs["headers"] == {"Authorization": "Bearer test"}
    assert first.kwargs["params"] == {
        "country": "US", "title": "data analyst OR finance intern", "description": "text", "limit": 50,
    }
    assert second.kwargs["params"]["limit"] == 49
    assert job.url == LISTING["url"]


def test_missing_fields_and_unsupported_pay_stay_unknown():
    item = {"id": 4, "title": "Finance intern", "apply_url": "https://example.org/apply",
            "salary": {"currency": "USD", "period": "DAY", "max": 200}}
    (job,) = thejobsapi.parse({"jobs": [item]})
    assert job.url == item["apply_url"]
    assert job.locations == [] and job.posted_at is None and not job.has_description
    assert job.hourly_pay() is None


def test_source_errors_reach_the_pipeline():
    session = Mock()
    session.get.return_value.raise_for_status.side_effect = requests.HTTPError("rate limited")
    with pytest.raises(requests.HTTPError):
        thejobsapi.fetch(session, {"sources": {"thejobsapi": {"enabled": True}}, "_dry_run": True})
    session.get.assert_called_once()
