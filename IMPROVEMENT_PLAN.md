# LeafMods: improvement plan

Reviewed 2026-12-17. Every finding below comes from reading the code; nothing has been run yet, because the repo has no database schema or dependency list to run it with (see Phase 0). Line numbers refer to `app.py` as of commit "README" (2026-04-29).

## The short version

`app.py` is 2,527 lines holding 43 routes, 45 separate database connections and every helper. Splitting it up is worth doing, but it isn't the most urgent problem. Reading it turned up **real security holes and a broken analytics pipeline** that the README describes as working. Since LeafMods is a portfolio piece, those matter more than the file size: a reviewer who opens the code will find them.

Order of work:
1. **Safety net**: make it runnable locally and add tests, so nothing breaks unnoticed.
2. **Security fixes**: small, targeted patches.
3. **Refactor**: split `app.py` into an app factory, services and blueprints, one piece at a time, with the tests passing after each.
4. **Cleanup and README accuracy.**

---

## Security issues (fix first)

| # | Issue | Where | Why it matters |
|---|---|---|---|
| S1 | **Editing a mod skips every upload check.** A new ZIP uploaded through Edit goes straight to B2: no ZIP validation, no extension check, no ClamAV scan, no hash. | `edit_mod`, L1660–1674 | Upload a clean mod, then replace it with anything through Edit. This defeats the main security feature. |
| S2 | **The malware scan fails open.** If `clamscan` errors, times out (hard-coded 30s, though the caller passes 120) or returns exit code 2, the code falls back to a 1 MB string search and then **accepts the file**. | `clam_scan`, L571–595 | With ClamAV down or slow, every upload passes. It should reject instead. |
| S3 | **One user's upload can overwrite another's file.** The B2 path is `game-slug/mod-slug.zip`, but titles are only checked for an exact match. "My Mod" and "my mod!" produce the same slug, so the second upload silently replaces the first user's file. Renaming in Edit can collide the same way. | L1336, L1393, L1657 | Someone could swap a popular mod's download for their own file. Use the mod's ID, or a random key, in the storage path. |
| S4 | **Stored XSS through support links.** `is_valid_support_link` only checks that the URL *contains* `ko-fi.com`, so `javascript:alert(1)//ko-fi.com` is accepted and rendered as an `href` on every mod page. | L407–408, `mod_page.html` L95–105 | Runs JavaScript in visitors' browsers. Parse the URL and require `https` plus an exact host match. |
| S5 | **Open redirect on login.** `next` is taken from the form or query string and redirected to without checking it. | L801, L835 | Lets phishing links pass through leafmods.com. Only allow relative paths. |
| S6 | **Google login trusts unverified emails.** If an account exists with that email, Google sign-in logs into it even when Google reports the email as unverified. | L1229–1251 | Possible account takeover. Require `verified_email` before matching an existing account. |
| S7 | **Production falls back to known secrets.** `SECRET_KEY` defaults to `dev_secret_change_me` and `ANALYTICS_SALT` to `CHANGE_ME_SALT` when the variables are missing. | L66, L111, `config.py` | A missing env var means forgeable sessions. In production, refuse to start instead. |
| S8 | CSRF protection is turned off on login, register, forgot-password, reset-password and resend. | several `@csrf.exempt` | Enables login CSRF; the forms can carry the token instead. |
| S9 | `/search` returns raw exception text to the browser. | L1982–1984 | Leaks internals. Log the error and return a generic message. |
| S10 | AutoFastDL runs steamcmd inside the web request: up to 15 minutes per attempt, with retries. The workshop ID isn't checked to be numeric. | `autofastdl/__init__.py` | A few builds can tie up every Gunicorn worker. Move it to a background job and validate the ID. |

## Bugs

| # | Bug | Where |
|---|---|---|
| B1 | **Analytics most likely records nothing.** `app.py` defines its own `track()` (L157), which replaces the imported one and calls `get_db_connection`. That name is never imported at module level in `app.py`, so every call raises a NameError, and the error is swallowed. That covers login, download, edit and search events. Separately, the beacon route that actually runs is the blueprint in `routes/`, which isn't CSRF-exempt (only the unused copy in `app.py` is), and `sendBeacon` can't send a token, so `view_end` is rejected too. Nothing ever tracks a `view` event at all, so views and CTR on the dashboard are always 0. **Confirm by running once Phase 0 is done.** | L113–196, `routes/analytics_beacon.py` |
| B2 | **Overly broad comment filter.** Matching is by substring, so "cum" blocks "document" and "accumulate", "anal" blocks "analysis", "spic" blocks "spicy", "coon" blocks "raccoon", and any `http` link is blocked. | L1706–1726 |
| B3 | Duplicate definitions; the second silently replaces the first: `is_comment_clean` (L288 and L1719), `admin_required` (L1811 and L2342, with different signatures), `beacon_bp`, `track`, and four `/admin/analytics*` routes that duplicate the blueprint's and never run. | various |
| B4 | `register()` sets the **global** logger to DEBUG on every request. | L850 |
| B5 | Upload reads `tags` and `dependencies` but never saves them (Edit does). | L1318–1319, L1406 |
| B6 | Deleting a mod leaves its B2 files, gallery images, comments and votes behind, unless the database cascades. The schema isn't in the repo, so this can't be checked yet. | L1879–1886 |
| B8 | **The analytics dashboard and the tracker disagree on column names.** `admin/analytics_bp.py` queries `event_type` and `referrer`; `track()` writes `type` and `ref_host`. The reconstructed `schema.sql` papers over this with generated columns; Phase 1 should make the code consistent and drop them. | `admin/analytics_bp.py` L45–56, `utilities/analytics.py` |
| B7 | `upload_to_b2` reads up to 200 MB into memory and re-authorizes with B2 on every call. The file hash `open()`s without closing. | L597–615, L1355 |

## Hygiene

- **No `requirements.txt`.** The deploy script (`scripts/ship-stage`) runs `pip install -r requirements.txt`, so a fresh deploy would fail.
- **No schema or migrations in the repo**, so nobody can run it locally.
- **No tests.**
- 38 inline `from db import get_db_connection` imports, about 10 duplicated imports at the top, 16 `print()` debug lines (some log user IDs and links).
- Four copies of nearly the same email HTML built with f-strings.
- **The README doesn't match the code:** it says HMAC-SHA256 (the code uses salted SHA-256), "clamdscan falling back to clamscan" (only `clamscan` is called), and "change password with current password verification" (it uses an email link). Fix the code or the wording.

---

## Target structure

```
leafmods/
├── wsgi.py                  # gunicorn entry: app = create_app()
├── leafmods/
│   ├── __init__.py          # create_app(): config, extensions, blueprints
│   ├── config.py
│   ├── extensions.py        # bcrypt, login_manager, limiter, csrf
│   ├── db.py                # one connection helper (context manager)
│   ├── models.py            # User
│   ├── services/
│   │   ├── email.py         # Mailjet + Jinja email templates
│   │   ├── storage.py       # B2 (streamed uploads, collision-proof keys)
│   │   ├── scanning.py      # zip checks + ClamAV (fail closed)
│   │   ├── images.py        # WebP resizing
│   │   ├── captcha.py
│   │   ├── moderation.py    # comment filter (word boundaries)
│   │   └── analytics.py     # the ONE track()
│   └── blueprints/
│       ├── auth.py          # login, register, logout, password reset
│       ├── verify.py
│       ├── oauth.py         # Google, GitHub
│       ├── mods.py          # browse, mod page, upload, edit, download
│       ├── social.py        # comments, likes, bookmarks
│       ├── account.py       # account, profiles, support links
│       ├── admin.py         # admin panel + analytics
│       └── search.py
├── templates/emails/        # verify, reset, change-password
├── schema.sql
├── requirements.txt
├── docker-compose.yml       # MySQL + Redis for local dev
└── tests/
```

URLs, template names and endpoint names stay the same. Templates call `url_for("mod_page")`, and moving routes into blueprints renames endpoints to `mods.mod_page`. Either update every `url_for` in the templates within the same step, or register endpoints with their old names. Phase 2 has to plan for this; it's the easiest way to break the site.

---

## Plan, with Qwen's share

Qwen (local Qwen3.6-35B-A3B through Pi) is good at **narrow, mechanical, checkable** work and weak at judgment calls across many files. So the rule is: **Qwen only gets tasks where the tests prove whether it succeeded**, and Claude or Codex reviews the diff before it's merged. Each task runs on its own git branch.

### Phase 0: safety net
| Task | Who | Why |
|---|---|---|
| Write `requirements.txt` from the imports | **Qwen** | Mechanical; checked by `pip install` in a fresh venv. |
| Reconstruct `schema.sql` from every SQL query in the code (tables, columns, likely types) | **Qwen** draft, Claude review | Tedious reading, perfect for a free model. Checked by loading it into MySQL and running the app. |
| `docker-compose.yml` with MySQL and Redis, plus a seed script with a few games, users and mods | Claude | Small setup work, and it has to be right. |
| Smoke tests: every page returns 200/302/403 as expected, login works, upload works with B2 and ClamAV mocked | Claude | The harness everything else depends on. |
| Unit tests for pure helpers (`slugify`, `mask_email`, `is_strong_password`, the comment filter) | **Qwen** | Self-contained, and pytest checks it. |

### Phase 1: security fixes (S1–S9, B1, B2)
**Claude**, one small commit each, each with a test proving the hole is closed. These need judgment about edge cases, so they're not a job for Qwen. Codex reviews them as a second pair of eyes.

### Phase 2: refactor
| Task | Who |
|---|---|
| Create `create_app()`, `extensions.py` and `services/`, and move the **first** blueprint (`search.py`, the smallest) as the template for the rest | Claude |
| Move each remaining blueprint, one per branch: `account`, `social`, `admin`, `oauth`, `verify`, `auth`, `mods` (largest last) | **Qwen**, following the first one as a pattern, with the rule "tests must pass, change nothing but imports and location." Claude reviews each diff. |
| Move the email HTML into `templates/emails/` | **Qwen** |
| Replace the repeated connect/close boilerplate with the `db.py` context manager | **Qwen**, one blueprint at a time |
| Fix every `url_for` in templates after endpoints move | **Qwen**, checked by the smoke tests (a missing endpoint is a 500) |

### Phase 3: cleanup
| Task | Who |
|---|---|
| Delete the dead duplicates, `print()` calls and duplicate imports | **Qwen** |
| Bring the README in line with the code | **Qwen** draft, you approve |
| Move AutoFastDL builds to a background job (RQ on the existing Redis) | Claude |

### What this tests about Qwen
By the end you'll know where the free model holds up: Phase 0 and the blueprint moves are good tests of Qwen following a pattern under a test suite. If its diffs keep needing rework, that's a useful answer too, and the work isn't wasted because Claude picks it up on the same branch.
