"""Publish only a previously checked Actions ZIP. Never run code from the artifact."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZipFile

REPO = "loner913/TikTokDownloader"
HISTORICAL = {
    "version": "v5.8-custom-20261210",
    "run_id": "48489969659",
    "artifact_id": "16374486493",
    "source_sha": "243ccfaaa46f3180f13e6cddf136228c3fe9f0bf",
    "sha256": "552bbe8ed34412cac159ecee5363918da9d2bc8b62983d695ecbec6738ca2a59",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def api(path, method="GET", body=None, *, binary=False, mime=None):
    host = "uploads.github.com" if mime else "api.github.com"
    if body is not None and not mime:
        body = json.dumps(body).encode()
    req = Request(f"https://{host}/repos/{REPO}/{path}", data=body, method=method)
    # The ZIP endpoint redirects to a temporary storage URL. Never forward the token.
    req.add_unredirected_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    req.add_header("Accept", "application/vnd.github+json")
    if body is not None:
        req.add_header("Content-Type", mime or "application/json")
    with urlopen(req, timeout=90) as response:
        return response.read() if binary else json.load(response)


def validate(p):
    require(p["mode"] in ("verify", "publish"), "Invalid operation")
    require(p["mode"] != "publish" or p.get("confirm") == p["version"],
            "Re-enter the exact tag to approve publication")
    require(re.fullmatch(r"v[0-9]+(?:\.[0-9]+){1,2}-custom-[0-9]{8}(?:-[a-zA-Z0-9]+)*",
                         p["version"]), "Invalid custom tag")
    for key, pattern in (("run_id", r"[1-9][0-9]*"), ("artifact_id", r"[1-9][0-9]*"),
                         ("source_sha", r"[0-9a-f]{40}"), ("sha256", r"[0-9a-f]{64}")):
        require(re.fullmatch(pattern, p[key]), f"Invalid {key}")
    if any(p[k] == HISTORICAL[k] for k in ("version", "run_id", "artifact_id")):
        require(all(p[k] == value for k, value in HISTORICAL.items()),
                "Build #9 has a fixed version, source and digest")
        require(not p.get("notes", "").strip(), "Use the reviewed build #9 notes")
        return True
    require(p.get("notes", "").strip(), "Public release notes required")
    return False


def check_run(run_id, workflow, event=None, sha=None):
    run = api(f"actions/runs/{run_id}")
    require(run["repository"]["full_name"] == REPO and run["head_repository"]["full_name"] == REPO
            and run["status"] == "completed" and run["conclusion"] == "success"
            and run["path"] == ".github/workflows/" + workflow
            and (not event or run["event"] == event) and (not sha or run["head_sha"] == sha),
            f"Unexpected source or failed workflow {run_id}")
    return run


def check_origin(p, historical):
    rid, sha = p["run_id"], p["source_sha"]
    if historical:
        check_run("48489172261", "pr-checks.yml", "pull_request", sha)
        run = check_run(rid, "Manually_build_executable_programs.yml", "workflow_dispatch", sha)
        require(run["run_number"] == 9, "Historical build number mismatch")
    else:
        run = check_run(rid, "Custom_engine_build.yml")
        if run["event"] == "pull_request":
            require(run["head_sha"] == sha, "PR source mismatch")
        else:
            require(run["event"] == "workflow_dispatch" and run["head_branch"] == "master",
                    "Unknown build entry")
        jobs = api(f"actions/runs/{rid}/jobs?filter=latest&per_page=100")["jobs"]
        successful = {job["name"] for job in jobs if job["conclusion"] == "success"}
        require({"Windows offline regression", f"Package Windows X64 @ {sha}"} <= successful,
                "Missing regression or package job for this commit")
    artifact = api("actions/artifacts/" + p["artifact_id"])
    require(str(artifact["id"]) == p["artifact_id"] and not artifact["expired"]
            and str(artifact["workflow_run"]["id"]) == rid
            and artifact["workflow_run"]["head_sha"] == run["head_sha"]
            and artifact["digest"] == "sha256:" + p["sha256"]
            and re.fullmatch(r"DouK-Downloader_Windows_X64_[0-9]{8}", artifact["name"]),
            "Expired or mismatched Windows X64 artifact")
    return artifact


def verify_zip(p, artifact, data):
    require(len(data) == artifact["size_in_bytes"] and hashlib.sha256(data).hexdigest() == p["sha256"],
            "Downloaded ZIP differs from accepted bytes")
    with ZipFile(io.BytesIO(data)) as archive:
        names = [name.lower().replace("\\", "/") for name in archive.namelist()]
        require(names.count("douk-downloader.exe") == 1, "Unexpected executable layout")
        for name in names:
            require(not name.startswith("/") and not {"..", "volume", ".git", ".env"} & set(name.split("/"))
                    and not name.endswith((".db", ".sqlite", ".sqlite3", ".log", "/cookie.txt", "cookie.txt")),
                    "Unexpected runtime data or unsafe archive path")


def check_available(tag):
    refs = api("git/matching-refs/tags/" + tag)
    require(not any(r["ref"] == "refs/tags/" + tag for r in refs), "Tag already exists")
    page = 1
    while True:
        releases = api(f"releases?per_page=100&page={page}")
        require(not any(r["tag_name"] == tag for r in releases), "Release already exists")
        if len(releases) < 100:
            return
        page += 1


def publish(p, filename, data, notes):
    tag, sha = p["version"], p["source_sha"]
    # Create-only operations. For a partial failure preserve the tag/draft for manual review.
    ref = api("git/refs", "POST", {"ref": "refs/tags/" + tag, "sha": sha})
    require(ref["object"]["sha"] == sha, "Tag did not point at the built source")
    draft = api("releases", "POST", {
        "tag_name": tag, "target_commitish": sha, "name": "DouK-Downloader " + tag,
        "body": notes, "draft": True, "make_latest": "false",
    })
    require(draft["draft"] and draft["tag_name"] == tag, "Unexpected release draft")
    path = f"releases/{draft['id']}"
    sums = f"{p['sha256']}  {filename}\n".encode()
    for name, content, mime in [(filename, data, "application/zip"), ("SHA256SUMS.txt", sums, "text/plain")]:
        asset = api(path + "/assets?name=" + quote(name), "POST", content, mime=mime)
        require(asset["state"] == "uploaded" and asset["name"] == name and asset["size"] == len(content)
                and asset["digest"] == "sha256:" + hashlib.sha256(content).hexdigest(),
                "Uploaded asset mismatch. Review draft")
    require(api("git/ref/tags/" + tag)["object"]["sha"] == sha, "Tag changed during upload")
    result = api(path, "PATCH", {"draft": False, "make_latest": "false"})
    require(not result["draft"] and result["tag_name"] == tag, "Review release visibility")
    return result["html_url"]


def main(stage, p):
    require(stage in {"verify", "publish"} and os.environ["GITHUB_REPOSITORY"] == REPO
            and os.environ["GITHUB_REF"] == "refs/heads/master", "Run on master in the engine repository")
    historical = validate(p)
    require(stage != "publish" or p["mode"] == "publish", "Publication not requested")
    check_available(p["version"])
    artifact = check_origin(p, historical)
    filename = artifact["name"] + ".zip"
    data = api(f"actions/artifacts/{artifact['id']}/zip", binary=True)
    verify_zip(p, artifact, data)
    evidence = (f"**{p['version']}** · [{p['source_sha']}](https://github.com/{REPO}/commit/{p['source_sha']})\n\n"
                f"[Run {p['run_id']}](https://github.com/{REPO}/actions/runs/{p['run_id']}) · "
                f"Artifact {p['artifact_id']} · {filename} · {len(data)} bytes\n\nSHA-256: {p['sha256']}")
    notes = (Path(__file__).with_name("build-9.md").read_text(encoding="utf-8-sig") if historical
             else p["notes"].strip() + "\n\n" + evidence)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(evidence, file=summary)
        if stage == "publish":
            print("\nPublished:", publish(p, filename, data, notes), file=summary)
        else:
            print("\nVerified. This job made no changes.", file=summary)


if __name__ == "__main__":
    main(sys.argv[1], json.loads(os.environ["REQUEST"]))
