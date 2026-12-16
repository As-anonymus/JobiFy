"""The same job on another site, already acted on: held in Review with a note, never auto-applied twice."""
import asyncio
import json

import httpx

from jobapp import bank_similar
from jobapp.duplicates import find_twin
from jobapp.timeutil import now_utc

DESC = "Build GenAI products with LLMs and RAG for insurance claims. Python, LangChain, Azure."


def _embeddings(same: bool):
    def handler(request):
        texts = json.loads(request.content)["input"]
        return httpx.Response(200, json={"embeddings": [[1, 0] if same or i == 0 else [0, 1] for i, _ in enumerate(texts)]})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_nearly_the_same_title_at_the_same_company_is_a_twin(session, make_application):
    app = make_application(status="applied", title="AI / ML Engineer", company="Accenture in India")
    twin = asyncio.run(find_twin(session, "linkedin", "Accenture", "AI/ML Engineer", "", now_utc()))
    assert twin is not None and twin.id == app.job.id


def test_a_different_wording_counts_only_when_the_meaning_agrees(session, make_application):
    app = make_application(status="applied", title="AI Engineer, AI FDE", company="Databricks")
    app.job.description = DESC
    session.commit()
    args = (session, "linkedin", "Databricks", "Evergreen - AI Engineer, AI FDE", DESC, now_utc())
    assert asyncio.run(find_twin(*args, http=_embeddings(True))).id == app.job.id
    bank_similar._cache.clear()
    assert asyncio.run(find_twin(*args, http=_embeddings(False))) is None
    bank_similar._cache.clear()
    assert asyncio.run(find_twin(*args)) is None  # no local model: title only


def test_jobs_not_acted_on_or_at_another_company_are_not_twins(session, make_application):
    make_application(status="matched", title="Data Scientist", company="Acme Health")
    make_application(status="applied", title="Data Scientist", company="Zeta Systems")
    assert asyncio.run(find_twin(session, "linkedin", "Acme Health", "Data Scientist", "", now_utc())) is None


def test_the_card_names_the_twin(owner_client, session, make_application):
    first = make_application(status="applied", title="AI / ML Engineer", company="Accenture")
    second = make_application(status="matched", title="AI/ML Engineer", company="Accenture")
    second.job.duplicate_of_id = first.job.id
    session.commit()
    card = owner_client.get(f"/api/applications/{second.id}").json()
    assert card["duplicate_of"]["status"] == "applied" and card["duplicate_of"]["title"] == "AI / ML Engineer"
