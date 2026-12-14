"""Offline checks. None of these tests contacts GitHub."""
from hashlib import sha256
from io import BytesIO
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZipFile

import release as r


def zip_bytes(name):
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("DouK-Downloader.exe", b"test fixture")
        z.writestr(name, b"test")
    return data.getvalue()


class ReleaseTests(TestCase):
    def setUp(self):
        self.p = dict(r.HISTORICAL, mode="verify", notes="", confirm="")
        self.new = dict(self.p, version="v5.8-custom-20261215", run_id="12", artifact_id="23",
                        notes="Public notes", source_sha="a" * 40)
        self.mock = patch.object(r, "api")
        self.api = self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_baseline_fixed(self):
        self.assertTrue(r.validate(self.p))
        for field in ("version", "run_id", "artifact_id", "source_sha", "sha256"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                r.validate(dict(self.p, **{field: self.p[field][::-1]}))

    def test_confirmation_and_notes(self):
        with self.assertRaises(ValueError):
            r.validate(dict(self.p, mode="publish"))
        self.assertTrue(r.validate(dict(self.p, mode="publish", confirm=self.p["version"])))
        with self.assertRaises(ValueError):
            r.validate(dict(self.new, notes=""))
        self.assertFalse(r.validate(self.new))

    def test_existing_versions(self):
        for refs, releases in [([{"ref": "refs/tags/v1"}], []), ([], [{"tag_name": "v1"}])]:
            self.api.side_effect = [refs, releases]
            with self.assertRaises(ValueError):
                r.check_available("v1")

    def test_zip_digest_and_runtime_data(self):
        for name in ("lib/ok", "Volume/private", "file.db", "../outside"):
            data = zip_bytes(name)
            p = {"sha256": sha256(data).hexdigest()}
            a = {"size_in_bytes": len(data)}
            if name == "lib/ok":
                r.verify_zip(p, a, data)
                with self.assertRaises(ValueError):
                    r.verify_zip(p, a, data[:-1] + b"x")
            else:
                with self.assertRaises(ValueError):
                    r.verify_zip(p, a, data)

    def test_dispatch_source_is_not_the_master_commit(self):
        run = dict(event="workflow_dispatch", head_branch="master", head_sha="b"*40)
        artifact = dict(id=23, expired=False, workflow_run={"id": 12, "head_sha": run["head_sha"]},
                        digest="sha256:" + self.new["sha256"], name="DouK-Downloader_Windows_X64_20261215")
        with patch.object(r, "check_run", return_value=run):
            for sha in [run["head_sha"], self.new["source_sha"]]:
                jobs = [{"name": name, "conclusion": "success"} for name in
                        ["Windows offline regression", f"Package Windows X64 @ {sha}"]]
                self.api.side_effect = [{"jobs": jobs}, artifact]
                if sha == self.new["source_sha"]:
                    self.assertEqual(r.check_origin(self.new, False), artifact)
                else:
                    with self.assertRaises(ValueError):
                        r.check_origin(self.new, False)

    def test_verify_cannot_publish(self):
        with patch.dict(r.os.environ, GITHUB_REPOSITORY=r.REPO, GITHUB_REF="refs/heads/master"):
            with self.assertRaises(ValueError):
                r.main("publish", self.p)
        self.api.assert_not_called()

    def test_simulated_publish_checks_both_attachments_before_publication(self):
        tag, sha = self.p["version"], self.p["source_sha"]
        data = b"original bytes"
        self.p["sha256"] = sha256(data).hexdigest()
        ref = {"object": {"sha": sha}}
        draft = {"id": 55, "tag_name": tag, "draft": True}

        def simulate(path, method="GET", body=None, **kwargs):
            if path == "git/refs":
                self.assertEqual(body, {"ref": "refs/tags/" + tag, "sha": sha})
                return ref
            if path == "releases":
                self.assertTrue(body["draft"])
                return draft
            if path.startswith("releases/55/assets?"):
                name = path.split("=")[1]
                expected = data if name == "test.zip" else (self.p["sha256"] + "  test.zip\n").encode()
                self.assertEqual(body, expected)
                return dict(state="uploaded", name=name, size=len(body), digest="sha256:"+sha256(body).hexdigest())
            if path == "git/ref/tags/" + tag:
                return ref
            self.assertEqual((path, method, body), ("releases/55", "PATCH", {"draft": False, "make_latest": "false"}))
            return dict(draft=False, tag_name=tag, html_url="simulated")
        self.api.side_effect = simulate
        self.assertEqual(r.publish(self.p, "test.zip", data, "notes"), "simulated")
        self.assertEqual(self.api.call_count, 6)


if __name__ == "__main__":
    main()
