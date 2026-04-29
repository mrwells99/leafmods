# LeafMods

A production-grade file hosting and community platform built with Flask. Originally deployed as a mod hosting service, the platform demonstrates a full-stack Python web application with real-world security, cloud storage, and analytics infrastructure.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python / Flask |
| Database | MySQL with SQLAlchemy |
| Auth | Flask-Login, Flask-Bcrypt, OAuth (Google, GitHub) |
| File Storage | Backblaze B2 (S3-compatible cloud storage) |
| Image Processing | Pillow — automatic WebP conversion and resizing |
| Email | Mailjet API (verification, password reset) |
| Rate Limiting | Flask-Limiter backed by Redis |
| Security | Flask-WTF CSRF, bleach input sanitization, reCAPTCHA v2 |
| Malware Scanning | ClamAV / clamdscan integration on all file uploads |
| Deployment | Gunicorn + Nginx + systemd on Ubuntu |
| Frontend | Vanilla JS, Jinja2 templating, CSS |

---

## Features

### Security
- ClamAV malware scanning on every uploaded file before storage
- CSRF protection on all forms and AJAX endpoints
- Redis-backed rate limiting on auth, upload, and comment routes
- Input sanitization via `bleach` — strips HTML/XSS from all user content
- bcrypt password hashing with enforced strength requirements
- reCAPTCHA v2 on login and registration
- Content-hash based asset cache-busting
- Banned keyword filtering on user-generated content

### Authentication & Accounts
- Email/password registration with full email verification flow (token-based, time-limited)
- OAuth login via Google and GitHub (Flask-Dance)
- Password reset via secure email token
- Change password with current password verification
- Session management with Flask-Login

### File Handling
- ZIP file upload with validation (structure check, disallowed extension scanning, ClamAV scan)
- Automatic image optimization — uploads converted to WebP at 800px and 400px variants
- Cloud storage via Backblaze B2 with public CDN delivery
- 200MB upload limit with XHR-based upload progress tracking

### Platform Features
- Game and mod browsing with live search (AJAX)
- Mod pages with gallery images, like system, and comments
- Bookmarks system for games and mods
- User profiles with mod listings and support links (Ko-fi, Patreon, PayPal)
- Download counter with bot/scraper filtering
- 5-second countdown download page

### AutoFastDL
A built-in sub-application that automates FastDL mirror generation for game servers. Users input a Steam Workshop collection ID, and the tool handles downloading assets via SteamCMD and uploading them to Backblaze B2 for CDN delivery.

### Analytics
- Custom analytics pipeline tracking mod views, dwell time, downloads, and referrers
- Privacy-preserving — user identifiers are HMAC-SHA256 hashed with a server-side salt, never stored in plaintext
- Admin dashboard with time-series charts, top mods, referrer breakdown, and per-game filtering
- JavaScript beacon for view-end dwell time events

### Admin Panel
- Mod, user, and comment management
- User banning
- Full analytics dashboard with filterable event data

---

## Architecture

```
Flask App (Gunicorn)
├── app.py               # Core application, routes, auth
├── config.py            # Dev / Staging / Production configs
├── db.py                # Database connection helper
├── admin/
│   └── analytics_bp.py  # Admin analytics Blueprint
├── autofastdl/          # FastDL automation Blueprint
├── routes/
│   └── analytics_beacon.py
├── utilities/
│   └── analytics.py     # Event tracking helpers
├── templates/           # Jinja2 HTML templates
└── static/              # CSS, JS, images
```

---

## Deployment

The application was deployed on a Linux server with the following stack:

- **Gunicorn** as the WSGI server (multi-worker)
- **Nginx** as the reverse proxy handling SSL termination
- **systemd** service for process management and auto-restart
- **Redis** for rate limiting storage
- **MySQL** for application data
- Environment config loaded from `/etc/leafmods.env` in production

---

## Security Design Notes

**Malware scanning pipeline:** Every uploaded ZIP is written to a temp file, scanned with `clamdscan` (falling back to `clamscan`), and only moved to B2 storage on a clean result. The file is deleted immediately on any scan failure.

**File validation:** ZIP files are tested for corruption, inspected for disallowed extensions (`.exe`, `.dll`, `.bat`, `.js`, etc.), and rejected before scanning if violations are found.

**Analytics privacy:** The analytics system never stores raw IP addresses or user identifiers. All identifiers are HMAC-SHA256 hashed with a rotating server-side salt before being written to the database.

**Email verification:** Registration creates a `pending_users` record. The user receives a time-limited token link. Only on successful verification is the account promoted to the `users` table. Tokens are single-use and expire.

---

## Status

This project is no longer actively deployed but is maintained here as a portfolio piece. The codebase represents a fully functional production application.
