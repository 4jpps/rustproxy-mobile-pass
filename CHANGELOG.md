# Changelog

What changed, newest first. Started 2026-11-22 from the git history; each change is added here from now on.

## [Unreleased]

## [26.12.12.1810] - 2026-12-12

### Fixed
- A wrong saved password no longer keeps retrying every 10 seconds (which kept RustProxy's 15-minute lockout going). The app stops and says to fix it in Settings, or switch off and on to try again.
- When RustProxy rate-limits the phone, the app waits out the lockout (its Retry-After, else 15 minutes) before trying again; a network change still checks in straight away.

### Changed
- Code comments filled in.

## [26.12.07.2308] - 2026-12-07

- Date versions (YY.MM.DD.hhmm), like the other JPPS apps; this build was the first on Google Play (internal testing).
- Signed with the JPPS Android release key (one key for every JPPS app). Phones with an earlier GitHub build: uninstall it once, then install this one.
- README: GitLab is the primary home, GitHub is a read-only mirror.

## [0.2.0] - 2026-10-27

- Version 0.2.0: check in on the server's lease, every 30 s with RustProxy's 90-second passes.

## [0.1.0] - 2026-10-26

- Version 0.1.0.
- RustProxy Mobile Pass app: keep this phone's current IP inside RustProxy allow lists.
