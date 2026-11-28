# Boxaroo Jira ticket drafts

Source: `.claude/known-issues.md` (revised after the 10 Nov review). Issues 1, 8 and 9 are covered by the resume tickets (R2-R5), so they have no tickets of their own. Order within each section is priority order. "Blocked by" uses the ticket keys below.

## Epic E0: Restore baseline yield

Batches have stored about a tenth of a normal week since 22 Oct (known issue 0). Nothing in E1 pays off until this is understood.

### B1. Get diagnostics onto the scheduled-run host and read the next batch
- **Type:** Task | **Priority:** Highest | **Covers:** issue 0, roadmap T0
- **Scope:** Confirm the host runs PR #39 (`Driver started:` and `Page stats:` lines appear). After the batch, open the failure captures for page-1 timeouts (challenge markers, title, tile counts, suspect `/apis/` entries, `readyState`) and plot `browser_rss_mb`, `js_heap_used_mb`, `dom_nodes` and `shm_used_mb` against `pages_this_driver` for the tab crashes.
- **Acceptance criteria:** A written cause, or a narrowed list, for (a) page-1 timeouts and (b) tab crashes after 7-40 pages, recorded in `known-issues.md`.

### B2. A/B the pre-SKU commit against main
- **Type:** Investigation | **Priority:** High | **Covers:** issue 0, roadmap T0
- **Problem:** The collapse coincides with the first scheduled batch running SKU capture (PR #34) and grid-only tiles (PR #35). Correlation only: 14 Oct had four tab crashes on the old code.
- **Scope:** On the scheduled-run host, run one mid-sized category (drinks, ~70 pages) on `bbe58c7` and on `main`, close together in time.
- **Acceptance criteria:** Pages reached and failure type recorded for both. If only `main` fails, open a bug against the per-tile URL script or the grid selector.

### B3. Recycle the driver every N pages
- **Type:** Improvement | **Priority:** Medium (decide after B1)
- **Scope:** If B1 shows memory or `/dev/shm` growth, restart the driver every 10-15 pages using the existing `?pageNumber=N` restart. Costs about 90 s per restart, roughly 35 min on a 278-page category.
- **Blocked by:** B1

### B4. Circuit breaker and zero-row retry pass in the batch script
- **Type:** Story | **Priority:** High | **Covers:** issue 12, roadmap T6a
- **Problem:** A page-1 failure takes about 80 s, so a bad day starts 19 drivers back to back in under four hours and nothing is retried.
- **Scope:** In `Scripts/run_long_categories.sh`: after two or three consecutive page-1 or start-up failures, pause 30-60 min. At the end, re-run categories whose status file says `failed` with 0 rows, with a bounded number of passes. No checkpoint needed.
- **Acceptance criteria:** A simulated run of consecutive failures pauses before the next category. A zero-row failed category is retried at most N times and never duplicates rows.

## Epic E1: Reliable, resumable runs

Every page is saved as it is scraped, and a run can read its own checkpoint to continue a half-scraped category.

### R1. Trustworthy expected total — DONE (PR #37)
- **Covers:** issue 3 (roadmap T4). Confirmed on the 4 Nov batch: capped categories skip the scrape-gap check and carry `expected_total_capped: true`.

### R2. Page commit protocol and checkpoint file
- **Type:** Story | **Priority:** High | **Covers:** roadmap T2
- **Scope:** Append rows, fsync, then atomically update a checkpoint (`running` state, heartbeat, last committed page, URL). Build on the `<csv>.status.json` schema (`schema_version` 1).
- **Acceptance criteria:**
  - A killed run leaves a checkpoint in `running` state with a stale heartbeat.
  - Rows already in the CSV count as seen after a crash mid-page.
  - Regression tests cover a kill between append and checkpoint update.
- **Blocks:** R4, R6, R7

### R3. In-run retry and resume — DONE (PR #38)
- **Covers:** issue 9, roadmap T3. Landed without R2. First live run (8 Nov): retries and back-off worked mechanically but did not recover a page-1 timeout (see B1).

### R4. Cross-run resume
- **Type:** Story | **Priority:** High | **Covers:** issues 1, 8, 9, roadmap T5
- **Scope:** Read the category's checkpoint, preload seen SKUs from the CSV and continue at `last_committed_page + 1`. Resume within a batch window (e.g. 48 h from `started_at`), not "same calendar day only": capped categories take 5-6 h and batches run past midnight. Add `--no-resume`. Removes the duplicate rows from re-runs.
- **Acceptance criteria:** Re-running a half-scraped category inside the window adds no duplicate SKUs, including across midnight. A run outside the window starts fresh. `--no-resume` forces a fresh run.
- **Blocked by:** R2

### R5. Scheduler retry pass for partial categories
- **Type:** Story | **Priority:** Medium | **Covers:** roadmap T6
- **Scope:** Extend B4's retry pass to categories the checkpoints say are partial, in `Scripts/run_long_categories.sh` and the `Deploy/` systemd units, with a bounded number of passes.
- **Blocked by:** R4, B4

### R6. Report from checkpoints and add `--status`
- **Type:** Story | **Priority:** Medium | **Covers:** roadmap T8
- **Scope:** Build the run summary and a `--status` command from checkpoints instead of grepping logs.
- **Blocked by:** R2

### R7. Split `WoolworthsCategoryDataNormaliser`
- **Type:** Tech debt | **Priority:** Medium
- **Scope:** Extract (1) a pure `assess_category(total, scraped, error) -> (status, error)`, (2) a `PageCommitter` owning `seen_rows`, the sink and the parser call, (3) a thin scraper renamed to match (e.g. `WoolworthsCategoryScraper`). Leave `_get_products_data`, `ProductParser` and `WebDriver` alone.
- **Acceptance criteria:** `Tests/test_run_data_loss_regression.py` and the normaliser tests pass unchanged.
- **Blocked by:** R2. Do before R4-R5.

## Data quality

### D1. Make partial status visible to readers of the data
- **Type:** Story | **Priority:** High | **Covers:** issue 2
- **Problem:** Partial categories are marked only in `<csv>.status.json`. The CSV and `BoxarooApp/` still treat a partial category (e.g. pantry 599 of 8,858 on 4 Nov) as complete.
- **Scope:** Have the viewer read the status file and badge partial/failed categories. Show `expected_total_capped` categories as capped. Tighten the 50% gap threshold (value to be agreed). Do not backfill old CSVs; data from before the status file is unverified.
- **Acceptance criteria:** A partial category is visibly flagged in the viewer. Capped categories are not reported as complete or partial.

### D2. Collect only tiles from the product grid — DONE (PR #35)
- **Covers:** issue 4. Confirmed on 4 Nov: 0 duplicate SKUs and scraped equals found for every complete category. Still to confirm on beer-wine-spirits itself, which has not completed since.

### D6. Scrape capped categories by subcategory
- **Type:** Spike, then story | **Priority:** Medium | **Covers:** issues 6, 11, roadmap T9
- **Problem:** Six of 19 categories hit the 10,000-result cap, so they can never be shown complete, and they take most of the run time.
- **Scope:** Spike: do subcategory totals stay under 10,000, do they sum to a believable figure, and is there a filter that separates Marketplace items? Output is a written finding with a recommendation.

### D3. Tag or exclude Marketplace items
- **Type:** Story | **Priority:** Medium | **Covers:** issue 6
- **Problem:** About 291k incomplete lines are missing only `unit_price`, nearly all third-party Marketplace sellers. They make home-lifestyle 88% incomplete and also dominate pet, baby and cleaning.
- **Scope:** Detect Marketplace items, then tag them in a column or exclude them. SKU format is not a signal: every SKU in the 28 Oct and 4 Nov CSVs is numeric. Decide together with D6.

### D4. Reshuffle check
- **Type:** Task (was a spike) | **Priority:** Low | **Covers:** issue 7, roadmap T7
- **Problem:** Live tests showed results reshuffling between loads, but since D2 every complete category reconciles exactly with 0 duplicate SKUs, on categories of 29 pages or fewer.
- **Scope:** Once a large category completes, compare its SKU set with the previous week's and with `found`. Only look for a stable ordering if that shows a real gap.
- **Blocked by:** B1

### D5. Skip duplicate tiles to halve per-page work
- **Type:** Improvement | **Priority:** Low
- **Problem:** The DOM holds ~72 tiles per 36-product page. Dedupe hides the duplicates but extraction still does about twice the work.

## Validation and stability

### V1. Validate pagination recovery on a long category
- **Type:** Task | **Priority:** Medium
- **Scope:** Not testable since 22 Oct because no category has passed 41 pages. Once B1 is resolved, watch a batch for `Pagination recovery` and `Page retry` lines on the big categories.
- **Blocked by:** B1

### V2. Confirm badge-parsing layouts on a real run
- **Type:** Task | **Priority:** Low
- **Scope:** `Lowest price in N days`, `Sold by`, `BONUS CONTAINER CREDIT^` and `EST. RESTOCK` are covered only by hand-written tiles. Group names in the new CSVs by badge text and confirm none leak through. The bulleted `Promoted` fix is confirmed (0 on 4 Nov).

### V3. Chrome stability
- **Type:** Investigation | **Priority:** Folded into B1 | **Covers:** issue 10
- **Scope:** `tab crashed` is back since 28 Oct after 7-40 pages on Chrome 147.0.7727.101. Handled by B1-B3.

## Housekeeping

### H1. Refresh `known-issues.md` — DONE (10 Nov)
