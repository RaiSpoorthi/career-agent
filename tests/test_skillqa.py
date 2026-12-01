"""Raise ATS questions: only what you confirm, in your words, reaches the profile."""

import shutil
from datetime import datetime

import pytest

from career import guard, keywords, skillqa
from career.profile import ROOT, Profile
from career.tracker import Tracker

JD = ("Software Engineer. You will build services with Ansible and Docker, and write REST APIs in Python. "
      "Requirements: experience with Ansible playbooks, Git and CI/CD; Ansible is a must.") * 2


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "profile").mkdir()
    shutil.copy(ROOT / "profile" / "baseline.example.yaml", tmp_path / "profile" / "baseline.yaml")
    t = Tracker(tmp_path)
    for n, score in enumerate(("80", "92")):
        row = t.add(company="Acme", role=f"SE {n}", url=f"https://jobs.lever.co/acme/{n}", location="Bengaluru",
                    text=JD, track="software", keyword_score=50, fit="APPLY", status="awaiting-human")
        folder = tmp_path / "output" / row["id"]
        folder.mkdir(parents=True)
        (folder / "analysis.json").write_text("{}", encoding="utf-8")
        t.update(row["id"], output_dir=f"output/{row['id']}", ats_score=score)
    return t, tmp_path


def load(root):
    return Profile.load(root / "profile" / "baseline.yaml")


def test_questions_come_from_resumes_under_the_target_and_stop_once_answered(setup):
    t, root = setup
    profile = load(root)
    questions = {q["name"]: q for q in skillqa.open_questions(t, profile)}
    assert "Ansible" in questions and [r["id"] for r in questions["Ansible"]["jobs"]] == ["J0001"]  # 92 is fine
    skillqa.save_answer(root, profile, "Ansible", "no")
    assert "Ansible" not in {q["name"] for q in skillqa.open_questions(t, load(root))}
    assert load(root).skill_level("Ansible") is None  # "no" adds nothing
    t.set_setting("ask_below", "0")
    assert skillqa.open_questions(t, load(root)) == []


def test_yes_needs_where_and_what_and_adds_a_bullet_the_guard_accepts(setup):
    t, root = setup
    profile = load(root)
    with pytest.raises(ValueError, match="job or project"):
        skillqa.save_answer(root, profile, "Ansible", "yes", where="", what="Wrote playbooks to set up servers.")
    with pytest.raises(ValueError, match="one line"):
        skillqa.save_answer(root, profile, "Ansible", "yes", where="helix", what="used it")
    skillqa.save_answer(root, profile, "Ansible", "yes", where="helix",
                        what="Wrote playbooks to configure the staging servers.",
                        now=datetime(2099, 1, 1))
    after = load(root)
    assert after.skill_level("Ansible") == "work" and "Ansible" in after.entries["helix"]["stack"]
    bullet = after.bullets["helix.you-ansible"]
    assert bullet["text"] == "Wrote playbooks to configure the staging servers (Ansible)."
    assert "Ansible" in keywords.match(after, JD).matched
    assert guard.check_bullet(after, "helix", "helix.you-ansible", "Configured staging servers with Ansible "
                                                                    "playbooks.") == []
    # the resume under the target made before the answer can now be revised
    assert [(r["id"], names) for r, names in skillqa.jobs_to_revise(t, after)] == [("J0001", ["Ansible"])]


def test_coursework_stays_familiar_only(setup):
    t, root = setup
    skillqa.save_answer(root, load(root), "Ansible", "coursework")
    after = load(root)
    assert after.skill_level("Ansible") == "academic"
    assert "Ansible" in keywords.match(after, JD).partial
    with pytest.raises(ValueError):
        skillqa.save_answer(root, after, "Ansible", "maybe")
