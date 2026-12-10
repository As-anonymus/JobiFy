# Naukri Recommended Jobs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every 2 hours, the Naukri scan also reads the five tabs on Naukri's Recommended Jobs page. Their jobs go through the same pipeline as search results, and each card shows where its job came from.

**Architecture:** A new method, `NaukriAdapter.discover_recommended()`, opens `/mnjuser/recommendedjobs`. It clicks each `.tab-list-item` and captures the `recom-jobs` JSON that the page itself loads. That JSON has the same shape as search results, so it is parsed with `parse_search_response`. `run_scan` calls the method when the read is due and appends the postings after the search results. `PortalState.reco_next_at` holds the 2-hour cadence. `Job.found_via` records the source, and the API and JobCard show it.

**Tech Stack:** Python 3 / FastAPI / SQLAlchemy (SQLite, auto-added columns via `backend/jobapp/migrate.py`) / Playwright; React + Vite + vitest.

**Spec:** `docs/superpowers/specs/2026-12-10-naukri-recommended-jobs-design.md`

## Global Constraints

- The page URL is `https://www.naukri.com/mnjuser/recommendedjobs`. The response marker is `/jobapi/v2/search/recom-jobs`. Tabs are `.tab-list-item`.
- The cluster ids in the request body's `"clusterId"` map to `found_via` keys and labels like this:

  | clusterId | `found_via` | Label |
  |---|---|---|
  | `null` or `apply` | `reco_apply` | Based on applies |
  | `RecoCID_recommended` | `reco_handpicked` | Handpicked |
  | `profile` | `reco_profile` | Profile match |
  | `preference` | `reco_preference` | Preferences match |
  | `similar_jobs` | `reco_similar` | You might like |
  | anything else | `reco_other` | Recommended |

  Search jobs are `search` with the label "Search". Invites keep their existing invite display; their `found_via` is `invite`.
- Never build or replay Naukri requests. Only `page.goto` the page and click `.tab-list-item` elements. Never click anything else on that page.
- Cadence: read at most once every 2 hours, during a normal Naukri scan, after the keyword searches. If the scan that included the read leaves `deferred > 0`, the next scan reads again.
- A recommendations failure (any `PortalError` or unexpected error) is logged and stored as `stats["reco_error"]`. The scan keeps its search results and the portal stays healthy. A login wall is `PortalNeedsLogin`, exactly as search treats it.
- First source wins: a job found by both search and a tab is stored once, with `found_via="search"`. Across tabs, the earlier tab in page order wins.
- Commit only explicit paths (`git commit -- <paths>`), because other agents may commit concurrently. Never merge or push. Fixtures must contain no owner data; leak-grep before committing.

## Review Focus

1. A tab is missing, renamed, or never loads its response. The other tabs are still read, and no exception escapes. *Task 1: `test_missing_tab_response_skips_that_tab`.*
2. The recommendations page shows a login wall. The scan reports `needs_login` as search does, with no silent empty result. *Task 1: `test_reco_login_wall_raises_needs_login`.*
3. Recommendations time out after search succeeded. Search matches are stored, `reco_error` is set and health is `ok`. *Task 1: `test_reco_failure_keeps_search_results`.*
4. The same job is in search and in a tab. It is stored once, as `search`. *Task 1: `test_search_wins_over_reco_for_same_job`.*
5. More matches than `MAX_DETAILS_PER_SCAN` (12). The next scan reads recommendations again, not 2 hours later. *Task 1: `test_deferred_reco_matches_reread_next_scan`.*

---

### Task 1: Read recommended jobs in the Naukri scan

**Files:**
- Modify: `backend/jobapp/portals/base.py` (add `JobPosting.found_via: str = "search"`, plus `found_via_label(key: str) -> str`)
- Modify: `backend/jobapp/portals/naukri/selectors.py` (add `RECO_URL`, `RECO_MARKER`, `RECO_TAB`, `RECO_CLUSTERS: dict[str | None, str]`)
- Modify: `backend/jobapp/portals/naukri/adapter.py` (add `discover_recommended`; `discover_invites` postings get `found_via="invite"`)
- Modify: `backend/jobapp/models.py`:
  - `PortalState.reco_next_at: datetime | None`
  - `Job.found_via: str | None`
- Modify: `backend/jobapp/scanner.py` (call the method when due; set the cadence; record the stats)
- Modify: `backend/jobapp/ingest.py` (`store_match` writes `found_via`)
- Modify: `backend/jobapp/api/schemas.py` and `backend/jobapp/api/applications.py` (`ApplicationCard.found_via: str = "search"` and `found_label: str = "Search"`; NULL rows read as search)
- Create: `tests/fixtures/naukri/recom_jobs_profile.json`. Take a scrubbed copy of `/private/tmp/claude-131784138/s/051387174074/scratchpad/naukri-reco/tabs/reco5.json`:
  - keep 3 `jobDetails` items, `recommendedClusters` and `noOfJobs`;
  - drop `sid`;
  - leak-grep it for the owner's name, email, phone and city of residence (the raw probe holds personal data; never copy anything else from that folder).
- Create: `tests/fixtures/naukri/reco_page.html` (a minimal page with five `.tab-list-item` elements: "Applies (27)", "Handpicked for you (74)", "Profile (74)", "Preferences (75)", "You might like (73)").
- Test: `tests/portals/naukri/test_adapter_reco.py` (browser, `-m browser`), `tests/test_scanner.py`, `tests/api/test_applications.py`

**Interfaces:**
- Consumes:
  - `parse_search_response(data: dict) -> tuple[list[JobPosting], int]`
  - `NaukriAdapter._capture_json`
  - the `_is_login_wall(status, url)` pattern
  - `run_scan(session, adapter, now, detail_delay, profile_delay, handoff_can_apply=False) -> dict`
  - `select_new_matches`
  - `MAX_DETAILS_PER_SCAN = 12`
- Produces:
  - `async NaukriAdapter.discover_recommended() -> list[JobPosting]`, with each posting's `found_via` in the keys above
  - `found_via_label(key: str | None) -> str`
  - `RECO_INTERVAL = timedelta(hours=2)` in `scanner.py`
  - API card fields `found_via: str` and `found_label: str`, used by Task 2

- [ ] **Step 1: Write the failing tests**

Browser tests in `test_adapter_reco.py`. Serve `reco_page.html` via `page.route`. When a tab is clicked, the page's own script POSTs `{"clusterId": <id>}` to a routed `…/jobapi/v2/search/recom-jobs`, which returns the fixture with distinct jobIds per cluster.

```python
async def test_reads_all_five_tabs_with_sources(...):
    postings = await adapter.discover_recommended()
    assert {p.found_via for p in postings} == {"reco_apply", "reco_handpicked", "reco_profile", "reco_preference", "reco_similar"}
    assert clicked_selectors_only(".tab-list-item")  # no other element clicked

async def test_same_job_in_two_tabs_keeps_first_tab(...):  # Applies before Handpicked
    assert [p.found_via for p in postings if p.portal_job_id == "081226050515"] == ["reco_apply"]

async def test_missing_tab_response_skips_that_tab(...):  # Profile's request is aborted
    assert "reco_profile" not in {p.found_via for p in postings} and len({p.found_via for p in postings}) == 4

async def test_reco_login_wall_raises_needs_login(...):  # goto lands on /nlogin/login
    with pytest.raises(PortalNeedsLogin): await adapter.discover_recommended()
```

Scanner tests in `test_scanner.py` use a fake adapter with `discover`, `discover_recommended` and `fetch_details`:

```python
def test_reco_read_when_due_and_sets_next_2h(...):
    stats = run(scan at now); assert fake.reco_calls == 1
    assert state.reco_next_at == now + timedelta(hours=2)
    run(scan at now + 30min); assert fake.reco_calls == 1

def test_reco_failure_keeps_search_results(...):  # discover_recommended raises PortalError("timeout")
    assert stats["reco_error"] == "timeout" and state.health == "ok" and stored_titles == {"Search job"}

def test_search_wins_over_reco_for_same_job(...):
    assert job.found_via == "search" and jobs_count == 1

def test_deferred_reco_matches_reread_next_scan(...):  # 15 matching reco postings
    assert stats["deferred"] == 3 and state.reco_next_at is None  # due on the next scan

def test_reco_stats_counted(...):
    assert stats["reco_seen"] == 5
```

API test:

```python
def test_card_shows_found_via_label(...):  # job.found_via = "reco_handpicked"
    assert card["found_via"] == "reco_handpicked" and card["found_label"] == "Handpicked"
    # legacy row with found_via NULL -> "search" / "Search"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_scanner.py tests/api/test_applications.py -q` and `.venv/bin/pytest tests/portals/naukri/test_adapter_reco.py -m browser -q`
Expected: FAIL. `discover_recommended`, `found_via` and `reco_next_at` don't exist yet.

- [ ] **Step 3: Implement**

`discover_recommended`:
- Open a new page in the `naukri` context, and close it in `finally`.
- Do the `goto` inside `page.expect_response(RECO_MARKER)`. Classify the first response by its request's `post_data` `clusterId` through `RECO_CLUSTERS`. A non-JSON or missing body skips that tab.
- If no tab elements are found and the URL is a login wall, raise `PortalNeedsLogin`.
- For each other `.tab-list-item`, in page order:
  - skip it if its cluster was already read;
  - click it inside `expect_response(RECO_MARKER, timeout=TIMEOUT_MS)`;
  - wait `random.uniform(2, 5)` s between tabs;
  - on a timeout, log and continue.
- Parse each body with `parse_search_response`, then `dataclasses.replace(p, found_via=key)`. Dedupe by `portal_job_id`, first wins.

`run_scan`:
- After invites, if `hasattr(adapter, "discover_recommended")` and `(state.reco_next_at is None or state.reco_next_at <= now)`:
  - `await profile_delay()`, then call it inside try/except;
  - `PortalNeedsLogin` re-raises; anything else sets `stats["reco_error"] = str(e)` after selection;
  - append the reco postings after the search postings;
  - `stats["reco_seen"] = len(reco)`.
- After selection:
  - if the read ran and `stats["deferred"] > 0`, set `state.reco_next_at = None`;
  - else if the read ran, set `now + RECO_INTERVAL`;
  - a failed read sets `now + RECO_INTERVAL`, so it doesn't hammer.

Also: `store_match` sets `job.found_via = p.found_via`. `found_via_label` maps the keys from Global Constraints, so `None`/`"search"` gives "Search" and `"invite"` gives "Invite".

- [ ] **Step 4: Run the tests to verify they pass**

Run:
- `.venv/bin/pytest -q`, expecting all pass (baseline 879);
- `.venv/bin/pytest -m browser -q`, expecting all pass (baseline 90).

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(naukri): read the Recommended Jobs tabs in the scan" -- backend/jobapp/portals/base.py backend/jobapp/portals/naukri/selectors.py backend/jobapp/portals/naukri/adapter.py backend/jobapp/models.py backend/jobapp/scanner.py backend/jobapp/ingest.py backend/jobapp/api/schemas.py backend/jobapp/api/applications.py tests/fixtures/naukri/recom_jobs_profile.json tests/fixtures/naukri/reco_page.html tests/portals/naukri/test_adapter_reco.py tests/test_scanner.py tests/api/test_applications.py
```

### Task 2: Show the source on job cards

**Files:**
- Modify: `frontend/src/api/types.ts` (`found_via: string; found_label: string;` on the card type)
- Modify: `frontend/src/components/JobCard.tsx` (put `card.found_label` in the chips row after the portal label, when it is non-empty and `card.invite` is null)
- Test: `frontend/src/components/JobCard.test.tsx`

**Interfaces:**
- Consumes: the API card fields `found_via` and `found_label` from Task 1.
- Produces: nothing new.

- [ ] **Step 1: Write the failing tests**

```tsx
it("shows where a recommended job came from", () => {
  render(<JobCard card={{ ...CARD, found_via: "reco_handpicked", found_label: "Handpicked" }} />);
  expect(screen.getByText("Handpicked")).toBeInTheDocument();
});
it("shows Search for search jobs and nothing extra for invites", () => {
  render(<JobCard card={{ ...CARD, found_via: "search", found_label: "Search" }} />);
  expect(screen.getByText("Search")).toBeInTheDocument();
  // with invite set: no "Search"/"Invite" chip from found_label
});
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run src/components/JobCard.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement the chip** (same chip markup as the existing ones), and update any test fixtures that build cards so they include the two fields.

- [ ] **Step 4: Run the full frontend suite and the build**

Run: `cd frontend && PATH=$HOME/.local/node/bin:$PATH npx vitest run && PATH=$HOME/.local/node/bin:$PATH NODE_OPTIONS=--use-system-ca npm run build`
Expected: all pass (baseline 117), build OK.

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(ui): show where each job was found" -- frontend/src/api/types.ts frontend/src/components/JobCard.tsx frontend/src/components/JobCard.test.tsx <any card fixtures touched>
```
