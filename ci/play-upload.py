#!/usr/bin/env python3
"""Upload a release to Google Play testing and keep the store listing in step with the repo.

Shared by the JPPS Android apps' CI (same file in each repo: ci/play-upload.py). Standard library plus the
`openssl` command only, so it runs on any runner. Everything happens in ONE Play edit: Play allows one open
edit per app, so two uploads at once would cancel each other.

  play-upload.py --package com.jpps.vpn --track internal --name 26.12.07.2308 --notes "..." \
      --bundle app.aab [--mapping mapping.txt] [--wear-bundle wear.aab] [--listing play/listing] [--dry-run]

Credentials: PLAY_SERVICE_ACCOUNT_JSON is the path of the service account's JSON key (a GitLab project file
variable). The account (claude-play) may release to testing tracks and edit store listings; it can't
publish to production.

Listing folder (optional): <dir>/<language>/title.txt, short.txt, full.txt, icon.png, feature.png,
phone-1.png ... and wear-1.png ... (Wear OS, square) Only what differs from Play is sent, so an unchanged listing never goes back to review.
"""
import argparse, base64, glob, hashlib, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
UPLOAD = "https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications"


def b64(b):
    """URL-safe base64 without padding, as JWTs require."""
    return base64.urlsafe_b64encode(b).rstrip(b"=")


def token(key_path):
    """Exchange the service account key for a short-lived OAuth access token (signed-JWT flow; signs with the openssl CLI)."""
    k = json.load(open(key_path))
    now = int(time.time())
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64(json.dumps({"iss": k["client_email"], "scope": "https://www.googleapis.com/auth/androidpublisher",
                            "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600}).encode())
    with tempfile.NamedTemporaryFile("w", delete=False) as f:
        os.chmod(f.name, 0o600)
        f.write(k["private_key"])
    try:
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f.name], input=head + b"." + claim,
                             capture_output=True, check=True).stdout
    finally:
        os.remove(f.name)
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": (head + b"." + claim + b"." + b64(sig)).decode()}).encode()
    return json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", body))["access_token"]


class Play:
    """Thin client for one app's Play edit. `id` (the open edit) is set by main() before any edit call."""
    def __init__(self, tok, package):
        self.tok, self.pkg = tok, package

    def call(self, method, url, data=None, ctype="application/json", ok404=False):
        """One API request; returns decoded JSON. Exits the script on HTTP errors, except a 404 returns None when ok404."""
        r = urllib.request.Request(url, data=data, method=method,
                                   headers={"Authorization": "Bearer " + self.tok, "Content-Type": ctype})
        try:
            with urllib.request.urlopen(r, timeout=600) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if ok404 and e.code == 404:
                return None
            sys.exit(f"Play {method} {url.split('/applications/')[-1]}: {e.code} {e.read().decode()[:400]}")

    def edit(self, path=""):
        return f"{API}/{self.pkg}/edits/{self.id}{path}"

    def up(self, path):
        return f"{UPLOAD}/{self.pkg}/edits/{self.id}{path}?uploadType=media"

    def bundle(self, f):
        """Upload an .aab into the open edit and return its versionCode."""
        vc = self.call("POST", self.up("/bundles"), open(f, "rb").read(), "application/octet-stream")["versionCode"]
        print(f"uploaded {os.path.basename(f)}: versionCode {vc}")
        return vc


def sync_listing(p, root):
    """Push store-listing text and images from the repo folder, one language per sub-folder.
    Compares against what Play has first (text equality, image SHA-256) and only sends differences."""
    for d in sorted(glob.glob(os.path.join(root, "*"))):
        lang = os.path.basename(d)
        read = lambda n: open(os.path.join(d, n)).read().strip() if os.path.exists(os.path.join(d, n)) else None
        want = {"title": read("title.txt"), "shortDescription": read("short.txt"), "fullDescription": read("full.txt")}
        have = p.call("GET", p.edit(f"/listings/{lang}"), ok404=True) or {}
        if any(v is not None and have.get(k) != v for k, v in want.items()):
            body = {"language": lang, **{k: (v if v is not None else have.get(k, "")) for k, v in want.items()}}
            p.call("PUT", p.edit(f"/listings/{lang}"), json.dumps(body).encode())
            print(f"listing {lang}: text updated")
        for kind, pattern in (("icon", "icon.png"), ("featureGraphic", "feature.png"), ("phoneScreenshots", "phone-*.png"), ("wearScreenshots", "wear-*.png")):
            files = sorted(glob.glob(os.path.join(d, pattern)))
            if not files:
                continue
            local = [hashlib.sha256(open(f, "rb").read()).hexdigest() for f in files]
            remote = [i.get("sha256") for i in (p.call("GET", p.edit(f"/listings/{lang}/{kind}")) or {}).get("images", [])]
            if local == remote:
                continue
            p.call("DELETE", p.edit(f"/listings/{lang}/{kind}"))
            for f in files:
                p.call("POST", p.up(f"/listings/{lang}/{kind}"), open(f, "rb").read(), "image/png")
            print(f"listing {lang}: {kind} updated ({len(files)})")


def changelog_notes(text, version):
    """The bullet points of `## [version]` in a CHANGELOG.md, as plain lines (Play allows 500 characters)."""
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line.startswith(f"## [{version}]")
        elif inside and line.strip().startswith("- "):
            out.append("• " + line.strip()[2:])
    notes = "\n".join(out)
    return notes if len(notes) <= 500 else notes[:497].rsplit("\n", 1)[0] + "\n…"


def main():
    """Open an edit, upload bundles, set the track's release, sync the listing, then commit (or discard with --dry-run)."""
    a = argparse.ArgumentParser()
    a.add_argument("--package", required=True)
    a.add_argument("--track", default="internal")
    a.add_argument("--name")
    a.add_argument("--notes", default="")
    a.add_argument("--changelog", help="take the notes from this CHANGELOG.md's section for --name")
    a.add_argument("--bundle", action="append", default=[])
    a.add_argument("--mapping")
    a.add_argument("--wear-bundle")
    a.add_argument("--listing")
    a.add_argument("--dry-run", action="store_true", help="do everything, then throw the edit away")
    o = a.parse_args()
    key = os.environ.get("PLAY_SERVICE_ACCOUNT_JSON") or sys.exit("PLAY_SERVICE_ACCOUNT_JSON isn't set.")
    p = Play(token(key), o.package)
    p.id = p.call("POST", f"{API}/{o.package}/edits", b"{}")["id"]
    if o.changelog and not o.notes and os.path.exists(o.changelog):
        o.notes = changelog_notes(open(o.changelog).read(), o.name)
    notes = [{"language": "en-US", "text": o.notes[:500]}] if o.notes else []
    if o.bundle:
        vcs = [p.bundle(f) for f in o.bundle]
        if o.mapping:
            p.call("POST", p.up(f"/apks/{vcs[0]}/deobfuscationFiles/proguard"), open(o.mapping, "rb").read(), "application/octet-stream")
            print("uploaded the R8 mapping")
        rel = {"name": o.name, "versionCodes": [str(v) for v in vcs], "status": "completed", "releaseNotes": notes}
        p.call("PUT", p.edit(f"/tracks/{o.track}"), json.dumps({"track": o.track, "releases": [rel]}).encode())
        print(f"{o.track}: {o.name}")
    if o.wear_bundle:
        tracks = [t["track"] for t in p.call("GET", p.edit("/tracks")).get("tracks", [])]
        wt = f"wear:{o.track}"
        if wt in tracks:
            vc = p.bundle(o.wear_bundle)
            rel = {"name": o.name, "versionCodes": [str(vc)], "status": "completed", "releaseNotes": notes}
            p.call("PUT", p.edit(f"/tracks/{wt}"), json.dumps({"track": wt, "releases": [rel]}).encode())
            print(f"{wt}: {o.name}")
        else:
            print(f"No {wt} track: add Wear OS as a form factor in Play Console to ship the watch app. Skipped it.")
    if o.listing:
        sync_listing(p, o.listing)
    # Nothing is live until the edit is committed; a dry run deletes it instead.
    if o.dry_run:
        p.call("DELETE", p.edit())
        print("dry run: edit discarded")
    else:
        p.call("POST", p.edit(":commit"))
        print("saved on Google Play")


if __name__ == "__main__":
    main()
