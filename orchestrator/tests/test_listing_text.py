import asyncio

import pytest

from task_store import TaskStore

TEXT = "Backend Developer (Python) — " + "FastAPI, PostgreSQL ve Docker ile servis geliştireceksin. " * 8


@pytest.fixture
def store(orch, tmp_path, monkeypatch):
    store = TaskStore(tmp_path / "data" / "savas.db")
    monkeypatch.setattr(orch, "task_store", store)
    yield store
    store.close()


def send(orch, **fields):
    return asyncio.run(orch.receive_listing_text(orch.ListingText(**{"url": "", "text": TEXT, **fields})))


@pytest.mark.parametrize("value, job_id", [
    ("https://www.linkedin.com/jobs/view/4471296978/", "4471296978"),
    ("https://tr.linkedin.com/jobs/view/backend-developer-at-acme-4471296978?trk=x", "4471296978"),
    ("https://www.linkedin.com/comm/jobs/view/4471296978", "4471296978"),
    ("https://www.linkedin.com/jobs/search/?currentJobId=4471296978&keywords=python", "4471296978"),
    ("Bu ilana bak: https://www.linkedin.com/jobs/view/4471296978", "4471296978"),
    ("https://www.linkedin.com/in/someone", None), ("https://example.com/jobs/view/4471296978", None),
])
def test_linkedin_job_id(orch, value, job_id):
    assert orch.linkedin_job_id(value) == job_id


def test_new_listing_is_added_with_its_text(orch, store):
    answer = send(orch, url="https://www.linkedin.com/jobs/view/4471296978/?trk=x", title=" Backend\n Developer ",
                  company="Acme")
    assert answer["created"] and answer["goal_resumed"] is None
    job = store.find_job_by_external("linkedin", "4471296978")
    assert (job["title"], job["company"], job["status"]) == ("Backend Developer", "Acme", "new")
    assert job["url"] == "https://www.linkedin.com/jobs/view/4471296978/"
    assert job["description"] == TEXT.strip()

    # the same listing again only replaces the text
    again = send(orch, url="https://www.linkedin.com/jobs/view/4471296978", text=TEXT + " Güncel.")
    assert not again["created"] and again["job_id"] == job["job_id"]
    assert store.find_job_by_external("linkedin", "4471296978")["description"].endswith("Güncel.")


def test_waiting_goal_goes_on(orch, store, monkeypatch):
    send(orch, url="https://www.linkedin.com/jobs/view/4471296978", title="Java Yazılım Mühendisi")
    job = store.find_job_by_external("linkedin", "4471296978")
    store.save_goal({"goal_id": "7844fb3a-2d53-4fec-b97d-46d6276fc5e1", "kind": "job_week", "status": "waiting",
                     "budget": 120000, "steps": [{"job_id": job["job_id"], "status": "needs_text"}]})
    started = []
    monkeypatch.setattr(orch, "start_goal", started.append)

    answer = send(orch, url="https://www.linkedin.com/jobs/view/4471296978")
    assert answer["goal_resumed"] == "7844fb3a-2d53-4fec-b97d-46d6276fc5e1"
    assert started == ["7844fb3a-2d53-4fec-b97d-46d6276fc5e1"]
    goal = store.get_goal("7844fb3a-2d53-4fec-b97d-46d6276fc5e1")
    assert goal["status"] == "running" and goal["steps"][0]["status"] == "pending"


@pytest.mark.parametrize("fields, detail", [
    ({"url": "https://www.linkedin.com/in/someone"}, "LinkedIn ilan linki bulunamadı"),
    ({"url": "https://www.linkedin.com/jobs/view/4471296978", "text": "kısa"}, "İlan metni çok kısa"),
    ({"url": "https://www.linkedin.com/jobs/view/4471296978", "text": "x" * 20001}, "at most 20000"),
])
def test_refused(orch, store, fields, detail):
    with pytest.raises(orch.HTTPException) as refused:
        send(orch, **fields)
    assert refused.value.status_code == 422 and detail in refused.value.detail
    assert store.find_job_by_external("linkedin", "4471296978") is None
