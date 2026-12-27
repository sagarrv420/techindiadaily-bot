#!/usr/bin/env python3
"""Post one ready-made video (drafts/<name>/reel.mp4 + caption.txt) on Instagram as a reel.

For videos made outside the news pipeline, such as the cartoon "how things work" ones, and only when Sagar asks for
that video. Runs from post-video.yml. It posts LIVE.
"""
import argparse, datetime, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import IST, ROOT, load_state, run, save_state


def problem(name, root=ROOT):
    """Why this folder can't be posted, or None."""
    if not name or os.path.basename(name) != name or name.startswith("."):
        return f"not a draft folder name: {name!r}"
    for f in ("reel.mp4", "caption.txt"):
        path = os.path.join(root, "drafts", name, f)
        if not os.path.isfile(path) or not os.path.getsize(path):
            return f"drafts/{name}/{f} is missing or empty"
    return None


def public_copy(name):
    """The video's address in this public repo, for Instagram to fetch when its upload server refuses the file
    (27 Dec 2026: direct uploads refused, and the outside video host was down). The commit is in the address because
    GitHub can keep serving the old file under a branch name for a few minutes after a change."""
    repo, sha = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_SHA")
    return f"https://raw.githubusercontent.com/{repo}/{sha}/drafts/{name}/reel.mp4" if repo and sha else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="folder name under drafts/")
    ap.add_argument("--container", default="", help="publish this already-uploaded container instead of uploading again")
    a = ap.parse_args()
    bad = problem(a.name)
    if bad:
        sys.exit(bad)
    cmd = [sys.executable, "pipeline/publish.py", "--dir", os.path.join("drafts", a.name), "--reel", "--feed"]
    if a.container:
        cmd += ["--container", a.container]
    if public_copy(a.name):
        os.environ["REEL_VIDEO_URL"] = public_copy(a.name)  # publish.py tries it first, then the direct upload
    r = run(cmd)  # publish.py refuses anything already in posted.log
    print((r.stdout + r.stderr).replace(os.environ.get("IG_ACCESS_TOKEN") or "~~", "***")[-8000:], flush=True)
    if r.returncode:
        sys.exit(r.returncode)
    state = load_state()
    state["last_publish"] = datetime.datetime.now(IST).isoformat()  # the next scheduled reel keeps its 45 min gap
    save_state(state)


if __name__ == "__main__":
    main()
