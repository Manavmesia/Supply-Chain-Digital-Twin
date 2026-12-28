# Codebase Audit Report — 2026-12-28

Standard applied: *Master Production Grade Engineering Audit*.
Base: branch `fix/full-stack-check`. Changes are uncommitted on `audit/production-hardening`.

## Verdict

**Not ready for production.** The security and data-integrity defects listed as fixed are closed, but the open High items below affect whether the system's decisions and records can be trusted. It is suitable as a proof of concept or demo.

## Fixed

| Severity | Problem | Fix |
| --- | --- | --- |
| Critical | With `ENVIRONMENT=production`, a fresh install seeded the four demo accounts, so `admin` / `admin123` signed in with full rights (reproduced) | Demo accounts are seeded in development only; the production build no longer pre-fills or shows them. Existing databases need their passwords reset (see below) |
| High | The CEO agent used the AI model's answer as the final approval, with no rule check, so a model could approve an order the rules escalate or reject | The written rules are now a floor; the model may only be stricter |
| High | In development mode an invalid or expired token was treated as `admin`, so a viewer with an expired token gained admin rights | A token that is present must be valid (401) |
| High | What-if simulations wrote real purchase orders and reports, and could reserve stock | Simulations run with business writes switched off; regression test fails without the guard |
| High | No `.dockerignore`: a backend image build would copy `.env` (including the API key variable), local databases and `.venv` | Added for both images; verified absent from the built image |
| High | Production had no way to create a user, so nobody could log in | `scripts/create_user.py`; verified in the production container |
| Medium | A product with no supplier erased the events and decisions recorded for earlier products | Appends to the accumulated history |
| Medium | Text on every signed-in page failed WCAG AA contrast; form fields had no labels; clickable cards could not be used from the keyboard; dialogs ignored Escape | Darker shades of the same colours, labels, keyboard support, Escape to close |
| Medium | At phone width the sidebar left 136px for content and pages overflowed by up to 470px; collapsing it on desktop left an empty gap | Sidebar collapses on narrow screens, grids and rows wrap |
| Medium | The workflow page polled every 450ms forever after a run ended, and an escalated run left the Run button disabled; the simulation poll survived leaving the page | Polling stops on finished runs and on unmount |
| Medium | Orders page showed a made-up $176,900 revenue when statistics were unavailable | Shows a dash |
| Low | Auto-generated purchase orders used the wrong field for the SKU, so it was saved as `SKU-001` | Field name corrected |
| Low | "Ocean" freight was costed as road in the carbon estimate | Treated as sea |
| Low | No index for order lookup by workflow in SQLite, or for order items by order in either database | Indexes added |
| Medium | Development servers, which skip authentication, were published on all network interfaces | Compose binds them to `127.0.0.1` |
| Medium | Unauthenticated `/health` returned connection error details | Production returns `error` only; details are logged |
| Medium | Production CORS trusted any localhost port; the 500 handler echoed any origin containing "localhost" | Exact matching; localhost pattern only outside production |
| Medium | Full Python tracebacks were stored in workflow state that the API returns | Logged instead |
| Medium | Production frontend image returned 404 on refreshing any page but `/`, and had no way to set the API address | `nginx.conf` with SPA fallback and security headers; `VITE_API_URL` build argument |
| Low | A failed commit at the end of a request was silently discarded | Now logged |
| Low | SQLite connections were not closed by their `with` blocks | Closed on exit |
| Low | Missing favicon (`/vite.svg` returned 404) | Points to the existing icon |

## Removed

- Unused code: `BaseConsumer`, unused persistence, agent and auth helpers, 38 unused imports and similar lint findings.
- Unused files: `main.py` stub, `db_browser.html` and `agent_trace.html` (unreferenced tools that sent no credentials and inserted API data as raw HTML), four unused images.
- Unused dependencies: `date-fns`, `echarts`, `echarts-for-react`; `python-jose` and its dependencies `ecdsa`, `rsa`, `pyasn1`, `six`.

- An unused variable block in the negotiation agent.

All removals are tracked in git and can be restored.

## Measurements

| Measure | Before | After |
| --- | --- | --- |
| Initial JavaScript | 538 kB (148 kB gzip) | 318 kB (104 kB gzip), pages load on demand |
| npm audit | 20 vulnerabilities (2 critical, 7 high) | 0 |
| pip-audit | 11 entries in 3 packages | 8 entries in `orjson` only |

| Accessibility violations (axe, WCAG 2 A/AA) | Contrast failures on all 9 signed-in pages, unlabelled controls on the workflow page | 0 on the pages and views checked |
| Horizontal overflow at 390px | 274–470px | 0 |
| 50-row workflow list lookup, SQLite with 20,000 orders (synthetic) | 34.9 ms | 0.09 ms |
| Lookup by order ID, PostgreSQL, 100,000-row temporary table (synthetic) | 3.2 ms | 0.03 ms |

The two timings come from a synthetic benchmark on one machine and show the effect of the index, not production latency. No load testing was done.

## Action needed on existing deployments

- A database created before this change may still hold `admin`, `operator`, `analyst` and `viewer` with published passwords. Reset each with `python -m scripts.create_user <name> --role <role>`.
- `sql/` scripts run only on a new database. On an existing one, run `CREATE INDEX idx_order_items_order_id ON order_items (order_id);`.

## Verification

| Check | Result |
| --- | --- |
| Tests with PostgreSQL | Before: 414 passed, 7 skipped. After: 423 passed, 7 skipped |
| Tests without PostgreSQL | 295 passed, 135 skipped |
| New regression tests | 9 in `test_audit_regressions.py`; those for the simulation, approval, supplier-history and ocean-freight fixes were seen to fail without the fix |
| TypeScript, ESLint, production build | Pass |
| Clean install of `requirements.lock`, `pip check` | Pass |
| Docker production images | Build and run (first round; not rebuilt after the later changes) |
| Compose development stack, isolated copy on spare ports with PostgreSQL, Redis and RabbitMQ | Healthy; a live order ran to `completed` without an AI model |
| Browser | 9 pages and the three workflow views at 1440, 768 and 390px; keyboard open and Escape close on one drawer; no console errors |

`test_live_groq_integration` is flaky when a real model is configured (6 of 6 failures on the unchanged code, 4 of 6 after the first round; see H-1). With model keys empty it passes. It was not modified.

The last change to the approval guard was covered by the test suite, not by another browser run.

## Open: needs your decision

| ID | Severity | Finding |
| --- | --- | --- |
| H-1 | High | Quality inspection is simulated: the defect rate is a hash of product and order IDs (0–6%, limit 3%). Orders can be rejected by chance. |
| H-2 | High | Event remediation reports actions it does not perform. Delay, supplier, quality and demand events only record messages such as "rerouted via air" or "safety stock raised 35%"; no shipment, supplier or stock record changes. |
| H-3 | High | Executive approval starts at $500,000 in code; README and `FINANCE_APPROVAL_THRESHOLD` say $50,000. The setting is never read. |
| H-4 | High | A finance denial is ignored: the approval rules read `approval_status`, which the finance agent never sets. It was wired up and then undone at your request, because the margin is unreliable: the whole restocking purchase is charged to the order that triggered it (one test order: -1268%), and a flat $150 or $650 shipping fee puts small orders at a loss. In a sample of 20 orders finance denied 8, and four existing tests that expect completion failed. Fix the margin calculation before turning this on. |
| H-5 | High | Automatic replenishment purchase orders are saved with a random supplier ID, a fixed supplier name and a $120 unit cost. |
| M-8 | Medium | Analytics and supplier endpoints return fixed, invented figures when a database query fails (for example 3 reports, fixed network health scores) instead of an error. |
| M-9 | Medium | Agents read values that nothing sets: the planner's demand-spike flag and the risk agent's supplier reliability score, so those rules never act. The pricing agent tells the model 35% where the code uses 40%. |
| M-10 | Medium | If starting a workflow fails, the workflow page retries through the order API, which can create a second real order. |
| L-5 | Low | Demand history is an all-time total, and warehouse load only ever increases. |
| L-6 | Low | Agents and pages repeat the same boilerplate, polling and dialog code; this was not consolidated. |
| M-1 | Medium | Two data stores (SQLite and PostgreSQL) hold the same records and are reconciled in the API layer. Choosing one would remove the largest source of complexity and bugs. |
| M-2 | Medium | The offline database fallback is built from `unittest.mock` objects in production code. |
| M-3 | Medium | Purchase orders accept unknown suppliers and products and fill in placeholder names; shipments accept unknown order IDs; delivered orders can be moved back to pending. |
| M-4 | Medium | `ENVIRONMENT` defaults to `development` (no authentication). Defaulting to production would be safer but changes local setup. |
| M-5 | Medium | No rate limit on workflow, simulation or event endpoints. Login limits are per process. |
| M-6 | Medium | Tokens are kept in `localStorage`; no Content-Security-Policy; no server-side logout. |
| M-7 | Medium | No CI pipeline, database backup, metrics or alerting. |
| L-1 | Low | `orjson` 3.13.0 has published advisories; no newer release was available. |
| L-2 | Low | PBKDF2 uses 100,000 iterations (OWASP suggests 600,000); changing it needs a rehash plan. |
| L-3 | Low | The backend container runs as root. A non-root user needs checking against the bind mount on Linux. |
| L-4 | Low | Schema is defined twice (`sql/` and Alembic), and the images `nginx:1.25` and `node:20` are old. |

## Coverage and limits

- Read: the backend application code and the frontend pages and components. Configuration, models and styles were also checked by tools and tests.
- Not tested: real AI model responses (test order data would have gone to the provider), load or stress, screen readers, browsers other than Chromium, the simulation and event actions through the UI, and dialogs other than the one driven by keyboard.
- Dialogs close on Escape but do not trap keyboard focus.
- Git history was not rescanned beyond the earlier search for Groq keys.
