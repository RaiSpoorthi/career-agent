"""Questions that raise ATS scores honestly: the Raise ATS page.

A resume can only match a job's keywords that your profile backs. When tailored resumes score under the
`ask_below` setting, the skills those jobs ask for that your profile lacks (or has as coursework only)
become questions for you: "Have you used Docker? Where, and what did you do with it?"

Your answers go to profile/skill_answers.yaml (personal, git-ignored, synced to the cloud like baseline.yaml)
and are merged into the profile when it loads (profile.merge_skill_answers). Nothing is added unless you
say yes and describe it in your own words; "no" is only remembered so the question isn't asked again.
After answering, `python jobs.py improve-ats` revises the waiting resumes the answers can help.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from career import keywords, taxonomy
from career.profile import SKILL_ANSWERS, Profile, profile_path

WAITING = ("packet-ready", "awaiting-human")
ANSWERS = ("yes", "coursework", "no")
MIN_WHAT, MAX_WHAT = 25, 260  # same limits as a resume bullet (career/guard.py)
LANGUAGES = {"python", "java", "javascript", "typescript", "go", "golang", "c", "c++", "c#", "ruby", "rust",
             "kotlin", "scala", "php", "sql", "bash", "powershell", "swift", "r"}
HEADER = ("# Your answers on the dashboard's Raise ATS page (career/skillqa.py). Personal: never committed.\n"
          "# yes = you used it in that job/project ('what' becomes a resume bullet you can reword);\n"
          "# coursework = 'Familiar with' only; no = never asked again. Edit or delete lines freely.\n")


def answers_file(root: Path) -> Path:
    return profile_path(root).with_name(SKILL_ANSWERS)


def load_answers(root: Path) -> list[dict[str, Any]]:
    path = answers_file(root)
    if not path.exists():
        return []
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("skills") or []


def skill_name(term: str) -> str:
    """The name a taxonomy term is saved under, so the keyword scan finds it in the profile."""
    return taxonomy.evidence_names(term)[0]


def _target(tracker) -> int:
    try:
        return int(tracker.setting("ask_below") or 0)
    except ValueError:
        return 0


def _score(row: dict[str, str]) -> int | None:
    try:
        return int(row["ats_score"])
    except (TypeError, ValueError):
        return None


def below_target(tracker) -> list[dict[str, str]]:
    """Waiting jobs with a tailored resume whose ATS estimate is under the target."""
    target = _target(tracker)
    return [r for r in tracker.rows() if r["status"] in WAITING and r["output_dir"] and target
            and (_score(r) is not None and _score(r) < target)]


def open_questions(tracker, profile: Profile) -> list[dict[str, Any]]:
    """One question per skill that resumes under the target miss, most-asked first.

    kind "missing": no evidence in your profile; "coursework": in your profile as academic only.
    """
    answered = {str(a.get("name") or "").lower() for a in load_answers(tracker.root)}
    found: dict[str, dict[str, Any]] = {}
    for row in below_target(tracker):
        kw = keywords.match(profile, tracker.jd_text(row["id"]))
        for term, kind in [(t, "missing") for t in kw.missing] + [(t, "coursework") for t in kw.partial]:
            name = skill_name(term)
            if name.lower() in answered:
                continue
            q = found.setdefault(name, {"name": name, "term": term, "kind": kind, "jobs": [], "mentions": 0})
            q["jobs"].append(row)
            q["mentions"] += kw.found.get(term, 1)
    return sorted(found.values(), key=lambda q: (-len(q["jobs"]), -q["mentions"], q["name"]))


def group_for(profile: Profile, term: str, name: str) -> str:
    """The resume Skills group a newly confirmed skill goes in (one of your skill_group_titles)."""
    groups = [g for g in profile.data.get("skill_group_titles") or {} if g != "familiar"]
    if name.lower() in LANGUAGES and "languages" in groups:
        return "languages"
    cat = taxonomy.category(term)
    if cat in groups:
        return cat
    if cat == "software" and "web" in groups:
        return "web"
    return next((g for g in ("tools", "devtools") if g in groups), groups[0] if groups else "tools")


def save_answer(root: Path, profile: Profile, term: str, answer: str, where: str = "", what: str = "",
                now: datetime | None = None) -> dict[str, Any]:
    """Record one answer. Raises ValueError when a "yes" lacks where/what (the profile must stay truthful)."""
    if answer not in ANSWERS:
        raise ValueError("Pick yes, coursework only, or no.")
    name = skill_name(term)
    what = " ".join((what or "").split())
    item: dict[str, Any] = {"name": name, "answer": answer}
    if answer == "yes":
        if where not in profile.entries:
            raise ValueError(f"Pick the job or project where you used {name}.")
        if not MIN_WHAT <= len(what) <= MAX_WHAT:
            raise ValueError(f"Describe what you did with {name} in one line ({MIN_WHAT}-{MAX_WHAT} characters). "
                             "It becomes a resume bullet, so only what really happened.")
        if name.lower() not in what.lower():
            what = f"{what.rstrip('.')} ({name})."  # the bullet must name the skill for the keyword to count
        item.update(where=where, what=what, group=group_for(profile, term, name))
    item["date"] = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    answers = [a for a in load_answers(root) if str(a.get("name") or "").lower() != name.lower()] + [item]
    path = answers_file(root)
    path.write_text(HEADER + yaml.safe_dump({"skills": answers}, sort_keys=False, allow_unicode=True,
                                            width=110), encoding="utf-8")
    return item


def jobs_to_revise(tracker, profile: Profile) -> list[tuple[dict[str, str], list[str]]]:
    """Resumes under the target that a "yes"/"coursework" answer given after they were made can now help,
    with the skills to add. Most recent answers matter: a resume made after the answer already has them."""
    helped: list[tuple[dict[str, str], list[str]]] = []
    answers = [a for a in load_answers(tracker.root) if a.get("answer") in ("yes", "coursework")]
    if not answers:
        return []
    for row in below_target(tracker):
        made = tracker.root / row["output_dir"] / "analysis.json"
        stamp = datetime.fromtimestamp(made.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if made.exists() else ""
        asked = {skill_name(t).lower() for t in taxonomy.find_terms(tracker.jd_text(row["id"]))}
        names = [a["name"] for a in answers if a["name"].lower() in asked and str(a.get("date") or "") >= stamp]
        if names:
            helped.append((row, names))
    return helped
