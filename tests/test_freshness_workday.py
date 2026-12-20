"""Fresh-jobs filter (max_age_days) and the read-only Workday source. No real site is contacted."""

from datetime import datetime, timedelta

from career import pipeline, sources

TODAY = datetime(2026, 12, 20, 9, 0)


def test_posted_date_reads_iso_and_epoch_ms():
    assert sources.posted_date("2026-12-18T10:00:00Z") == "2026-12-18"
    assert sources.posted_date("2026-12-18T10:00:00-05:00") == "2026-12-18"
    ms = int(datetime(2026, 12, 1, 12).timestamp() * 1000)
    assert sources.posted_date(ms) == "2026-12-01"
    assert sources.posted_date("") == "" and sources.posted_date("not a date") == ""


def test_workday_posted_text():
    assert sources.workday_posted("Posted Today", TODAY) == "2026-12-20"
    assert sources.workday_posted("Posted Yesterday", TODAY) == "2026-12-19"
    assert sources.workday_posted("Posted 2 Days Ago", TODAY) == "2026-12-18"
    assert sources.workday_posted("Posted 30+ Days Ago", TODAY) == "2026-11-20"
    assert sources.workday_posted("", TODAY) == ""


def test_boards_record_when_a_job_was_posted():
    gh = sources.parse_greenhouse({"jobs": [{"id": 1, "title": "Software Engineer", "absolute_url": "https://x/1",
                                             "first_published": "2026-12-19T08:00:00Z", "content": ""}]}, "Ex", "ex")
    assert gh[0].extra["posted"] == "2026-12-19"
    lever = sources.parse_lever([{"text": "SDE I", "hostedUrl": "https://jobs.lever.co/ex/1",
                                  "createdAt": int(datetime(2026, 12, 2).timestamp() * 1000)}], "Ex")
    assert lever[0].extra["posted"] == "2026-12-02"
    ashby = sources.parse_ashby({"jobs": [{"title": "SWE", "jobUrl": "https://a/1",
                                           "publishedAt": "2026-12-10T00:00:00Z"}]}, "Ex")
    assert ashby[0].extra["posted"] == "2026-12-10"


def _job(title, posted):
    return sources.Job(source="greenhouse", title=title, company="Ex", url=f"https://x/{title}",
                       location="Bengaluru", description="d", extra={"posted": posted})


def test_max_age_days_drops_old_listings_but_keeps_undated_ones(monkeypatch):
    fresh = (datetime.now() - timedelta(days=2)).date().isoformat()
    old = (datetime.now() - timedelta(days=40)).date().isoformat()
    data = {"jobs": []}
    cfg = {"greenhouse": [{"board": "ex", "company": "Ex"}], "max_age_days": 7}
    monkeypatch.setattr(sources, "parse_greenhouse",
                        lambda d, c, b="": [_job("Fresh SWE", fresh), _job("Old SWE", old), _job("Undated SWE", "")])
    jobs, _ = pipeline.discover(cfg, fetch_json=lambda url: data, delay=0)
    assert [j.title for j in jobs] == ["Fresh SWE", "Undated SWE"]
    cfg.pop("max_age_days")
    jobs, _ = pipeline.discover(cfg, fetch_json=lambda url: data, delay=0)
    assert len(jobs) == 3  # no setting: nothing is dropped for age


def test_workday_discovery_reads_public_json_and_filters():
    recent = "Posted 2 Days Ago"
    listing = {"jobPostings": [
        {"title": "SW Engineer", "externalPath": "/job/IN-Bengaluru/SW-Engineer_REF1", "locationsText":
         "IN - Bengaluru, India", "postedOn": recent},
        {"title": "Senior SW Engineer", "externalPath": "/job/IN-Bengaluru/Sr_REF2", "locationsText":
         "IN - Bengaluru, India", "postedOn": recent},
        {"title": "SW Engineer", "externalPath": "/job/US-Austin/SW_REF3", "locationsText": "Austin, TX",
         "postedOn": recent},
        {"title": "Associate SW Engineer", "externalPath": "/job/IN-Bengaluru/Assoc_REF4", "locationsText":
         "IN - Bengaluru, India", "postedOn": "Posted 30+ Days Ago"},
    ]}
    detail = {"jobPostingInfo": {"jobDescription": "<p>Build <b>APIs</b> in Python.</p>",
                                 "location": "IN - Bengaluru, India"}}
    posted, fetched = [], []

    def post_json(url, body):
        posted.append((url, body["searchText"]))
        return listing

    def fetch_json(url):
        fetched.append(url)
        return detail

    cfg = {"workday": [{"company": "Ex", "host": "ex.wd5.myworkdayjobs.com", "tenant": "ex", "site": "Ex",
                        "searches": ["engineer", "software"]}],
           "title_keywords": ["engineer"], "exclude_title_keywords": ["senior"],
           "locations": ["bengaluru", "india"], "max_age_days": 7}
    jobs, notes = pipeline.discover(cfg, fetch_json=fetch_json, fetch_text=lambda u: "", delay=0,
                                    post_json=post_json)
    assert notes == []
    assert [p[1] for p in posted] == ["engineer", "software"]
    assert all(p[0] == "https://ex.wd5.myworkdayjobs.com/wday/cxs/ex/Ex/jobs" for p in posted)
    assert len(jobs) == 1  # senior, outside India, older than 7 days and the duplicate are all dropped
    job = jobs[0]
    assert job.source == "workday" and job.url == "https://ex.wd5.myworkdayjobs.com/en-US/Ex/job/IN-Bengaluru/SW-Engineer_REF1"
    assert "Build APIs in Python." in job.description and job.location == "IN - Bengaluru, India"
    assert fetched == ["https://ex.wd5.myworkdayjobs.com/wday/cxs/ex/Ex/job/IN-Bengaluru/SW-Engineer_REF1"]


def test_workday_respects_robots():
    cfg = {"workday": [{"company": "Ex", "host": "ex.wd5.myworkdayjobs.com", "tenant": "ex", "site": "Ex"}]}

    def post_json(url, body):
        raise AssertionError("must not search a site whose robots.txt disallows it")

    jobs, notes = pipeline.discover(cfg, fetch_json=lambda u: {}, fetch_text=lambda u: "User-agent: *\nDisallow: /",
                                    delay=0, post_json=post_json)
    assert jobs == [] and "robots.txt" in notes[0]


def test_workday_application_is_handed_to_you():
    from career.autoapply import host_kind
    assert host_kind("https://ex.wd5.myworkdayjobs.com/en-US/Ex/job/X_REF1") == "unsupported"
