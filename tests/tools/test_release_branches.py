"""Offline branch and retry scenarios. No git command or network request leaves this runner."""
import json
import subprocess

import pytest

import release

REAL_LOAD_VERIFIED = release.load_verified

ENGINE, COOP = release.ENGINE_REPO, release.COOP_REPO
BASE, SOURCE, TREE, NEW, PROJECT, SNAP, LATER = (c * 40 for c in "1234567")


class Public:
    def __init__(self, root, channel, monkeypatch):
        self.root = root
        self.n = release.names_for(channel, "75")
        (root / self.n.work).mkdir(parents=True)
        self.refs = {repo: {"refs/heads/main": BASE, "refs/heads/dev": BASE} for repo in (ENGINE, COOP)}
        self.releases = {}
        self.latest = {repo: {"id": 1, "tag_name": "b73"} for repo in self.refs}
        self.calls = []
        self.fail = ""
        self.block = set()
        self.targets = {ENGINE: SNAP, COOP: PROJECT}
        self.local_tags = {}
        self.parent_tree = TREE
        self.digest = {ENGINE: "e" * 64, COOP: "a" * 64}
        self.verified = dict(project=PROJECT, engine=NEW, archive="fixture.zip",
                             exe_sha256=self.digest[ENGINE], zip_sha256=self.digest[COOP])
        monkeypatch.setattr(release, "load_verified", lambda *a: self.verified)
        monkeypatch.setattr(release, "check_public_sources", lambda *a: None)
        monkeypatch.setattr(release, "check_published_since", lambda *a: SNAP if channel == "stable" else None)
        if channel == "stable":
            for refs in self.refs.values():
                refs["refs/heads/dev"] = LATER

    def draft(self, dry=False):
        return release.draft(self.n, self.root, self.run, dry)

    def publish(self, dry=False):
        return release.publish(self.n, self.root, self.run, dry)

    def run(self, a, cwd):
        self.calls.append(a)
        def done(out="", code=0):
            return subprocess.CompletedProcess(a, code, out, "simulated interruption" if code else "")

        repo = ENGINE if cwd == self.root / "engine" else COOP
        if a[:2] == ["git", "ls-remote"]:
            repo = ENGINE if any(ENGINE in arg for arg in a) else COOP
            return done("\n".join(f"{sha}\t{ref}" for ref, sha in self.refs[repo].items() if ref in a))
        if a[:2] == ["git", "fetch"]:
            return done()
        if a[:3] == ["git", "merge-base", "--is-ancestor"]:
            return done(code=int(tuple(a[-2:]) in self.block))
        if a[:2] == ["git", "show"]:
            return done("snapshot\n\nSource tree: " + SOURCE)
        if a[:2] == ["git", "rev-list"]:
            return done(SNAP + " " + BASE)
        if a[:2] == ["git", "rev-parse"]:
            if a[-1].endswith("^{tree}"):
                return done(self.parent_tree if a[-1].startswith(SOURCE) else TREE)
            return done(self.local_tags.get(repo, ""))
        if a[:2] == ["git", "commit-tree"]:
            assert a[a.index("-p") + 1] == self.refs[ENGINE]["refs/heads/dev"]
            assert a.count("-p") == 1
            return done(SNAP)
        if a[:2] == ["git", "push"]:
            assert "--atomic" in a and not any(x.startswith(("+", "--force")) for x in a)
            if "--dry-run" not in a:
                if self.fail == "push " + repo:
                    return done(code=1)
                for refspec in a:
                    if ":refs/" in refspec:
                        sha, ref = refspec.split(":")
                        self.refs[repo][ref] = sha
            return done()
        if a[:2] == ["git", "tag"]:
            if "--list" in a:
                return done(self.n.tag if repo in self.local_tags else "")
            self.local_tags[repo] = a[-1]
            return done()
        if a[:2] == ["gh", "api"]:
            repo = ENGINE if ENGINE in a[-1] else COOP
            if a[-1].endswith("/latest"):
                return done(json.dumps(self.latest[repo]))
            assert "releases?" in a[-1]
            return done(json.dumps([self.releases[repo]] if repo in self.releases else []))
        if a[:2] == ["gh", "release"]:
            repo = a[a.index("--repo") + 1].split("/")[-1]
            if self.fail == a[2] + " " + repo:
                return done(code=1)
            if a[2] == "create":
                assert repo not in self.releases
                self.releases[repo] = dict(tag_name=self.n.tag, draft=True, prerelease=self.n.prerelease,
                                           assets=[dict(name=release.EXE_NAME if repo == ENGINE else self.n.asset,
                                                        digest="sha256:" + self.digest[repo])])
            else:
                assert a[2] == "edit" and self.releases[repo]["draft"]
                self.releases[repo]["draft"] = False
                if self.n.moves_main:
                    self.latest[repo] = {"id": 2, "tag_name": self.n.tag}
            return done()
        raise AssertionError(a)


@pytest.mark.parametrize("channel", ["dev", "stable"])
def test_channel_moves_only_its_branch_and_can_resume(work, monkeypatch, channel):
    public = Public(work, channel, monkeypatch)
    branch = "main" if channel == "stable" else "dev"
    steps = public.draft(True)
    public.publish(True)
    assert not public.calls
    assert all(any(x.endswith(":refs/heads/" + branch) for x in step.args)
               for step in steps if step.args[:2] == ["git", "push"])
    public.fail = "push " + ENGINE
    with pytest.raises(release.Refused):
        public.draft()
    public.fail = "push " + COOP
    with pytest.raises(release.Refused):
        public.draft()
    public.fail = "create " + COOP
    with pytest.raises(release.Refused):
        public.draft()
    public.fail = ""
    public.draft()
    public.draft()
    for repo, refs in public.refs.items():
        assert refs["refs/heads/" + branch] == refs["refs/tags/" + public.n.tag] == public.targets[repo]
        assert refs["refs/heads/dev" if channel == "stable" else "refs/heads/main"] == (LATER if channel == "stable" else BASE)
    assert sum(a[:2] == ["git", "commit-tree"] for a in public.calls) == int(channel == "dev")
    public.fail = "edit " + COOP
    with pytest.raises(release.Refused):
        public.publish()
    public.fail = ""
    public.draft()
    public.publish()
    public.publish()
    assert public.local_tags == public.targets


@pytest.mark.parametrize("problem", ["missing", "diverged", "source", "tree", "tag", "main", "stable"])
def test_preflight_refuses_before_push(work, monkeypatch, problem):
    public = Public(work, "stable" if problem == "stable" else "dev", monkeypatch)
    if problem == "missing":
        del public.refs[COOP]["refs/heads/dev"]
    elif problem == "diverged":
        public.block.add((BASE, PROJECT))
    elif problem == "source":
        public.block.add((SOURCE, NEW))
    elif problem == "tree":
        public.parent_tree = LATER
    elif problem == "tag":
        public.refs[ENGINE]["refs/tags/" + public.n.tag] = LATER
    elif problem == "main":
        public.refs[ENGINE]["refs/heads/main"] = LATER
        public.block.add((LATER, BASE))
    else:
        public.block.add((SNAP, LATER))
    with pytest.raises(release.Refused):
        public.draft()
    assert not any(a[:2] == ["git", "push"] for a in public.calls)


@pytest.mark.parametrize("change", ["branch", "tag", "latest", "asset", "published", "local"])
def test_retry_rechecks_remote_before_edit(work, monkeypatch, change):
    public = Public(work, "dev", monkeypatch)
    public.draft()
    if change == "branch":
        public.refs[ENGINE]["refs/heads/dev"] = LATER
    elif change == "tag":
        public.refs[COOP]["refs/tags/" + public.n.tag] = LATER
    elif change == "latest":
        public.latest[ENGINE]["id"] = 2
    elif change == "asset":
        public.releases[COOP]["assets"][0]["digest"] = "wrong"
    elif change == "published":
        public.releases[ENGINE]["draft"] = False
    else:
        public.local_tags[ENGINE] = LATER
    with pytest.raises(release.Refused):
        public.publish()
    assert not any(a[:3] == ["gh", "release", "edit"] for a in public.calls)


def test_post_push_divergence_prevents_success(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    run = public.run

    def drift(args, cwd):
        result = run(args, cwd)
        if args[:3] == ["gh", "release", "create"]:
            public.refs[COOP]["refs/heads/dev"] = LATER
        return result

    public.run = drift
    with pytest.raises(release.Refused, match="target"):
        public.draft()


def test_next_dev_extends_dev_even_when_main_is_older(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    for refs in public.refs.values():
        refs["refs/heads/dev"] = LATER
    public.draft()
    assert all(refs["refs/heads/main"] == BASE for refs in public.refs.values())


def test_cannot_resume_a_different_verified_archive(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    public.draft()
    public.verified["zip_sha256"] = "0" * 64
    with pytest.raises(release.Refused):
        public.publish()


def test_dev_snapshot_passes_exact_message_without_a_file(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    public.draft()
    commands = [args for args in public.calls if args[:2] == ["git", "commit-tree"]]
    assert commands == [["git", "commit-tree", TREE, "-p", BASE,
                         "-m", public.n.engine_title, "-m", "Source tree: " + NEW]]
    assert not (work / public.n.work / "engine-source.txt").exists()


def keep_public(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    public.verified["engine_source"] = "keep"
    public.targets[ENGINE] = BASE  # the tag lands on the public dev head
    return public


def test_keep_pushes_only_the_engine_tag_on_the_dev_head(work, monkeypatch):
    public = keep_public(work, monkeypatch)
    steps = public.draft(False)
    assert not any(a[:2] == ["git", "commit-tree"] for a in public.calls)
    engine_pushes = [s.args for s in steps if s.args[:2] == ["git", "push"] and s.repo == ENGINE]
    assert engine_pushes and all(
        [x for x in a if ":refs/" in x] == [f"{BASE}:refs/tags/{public.n.tag}"] for a in engine_pushes)
    coop_pushes = [s.args for s in steps if s.args[:2] == ["git", "push"] and s.repo == COOP]
    assert all(any(x.endswith(":refs/heads/dev") for x in a) for a in coop_pushes)
    assert public.refs[ENGINE] == {"refs/heads/main": BASE, "refs/heads/dev": BASE, "refs/tags/" + public.n.tag: BASE}
    assert public.refs[COOP]["refs/heads/dev"] == PROJECT
    assert public.releases[ENGINE]["assets"][0]["name"] == release.EXE_NAME
    public.draft()  # a retry resumes from the saved receipt
    saved = json.loads((work / public.n.work / "source-targets.json").read_text(encoding="utf-8"))
    assert saved[ENGINE] == BASE and saved["engine_source"] == "keep"
    public.publish()
    assert public.local_tags == public.targets
    assert not any(a[:2] == ["git", "commit-tree"] for a in public.calls)


def test_without_keep_the_snapshot_is_still_pushed(work, monkeypatch):
    public = Public(work, "dev", monkeypatch)
    steps = public.draft(False)
    assert any(a[:2] == ["git", "commit-tree"] for a in public.calls)
    engine_push = next(s.args for s in steps if s.args[:2] == ["git", "push"] and s.repo == ENGINE)
    assert f"{SNAP}:refs/heads/dev" in engine_push and f"{SNAP}:refs/tags/{public.n.tag}" in engine_push
    assert "engine_source" not in json.loads((work / public.n.work / "source-targets.json").read_text(encoding="utf-8"))


def test_keep_resume_refuses_when_public_dev_moved(work, monkeypatch):
    public = keep_public(work, monkeypatch)
    public.fail = "push " + COOP
    with pytest.raises(release.Refused):
        public.draft()
    public.fail = ""
    public.refs[ENGINE]["refs/heads/dev"] = LATER
    with pytest.raises(release.Refused):
        public.draft()


def test_keep_is_dev_only():
    with pytest.raises(release.Refused):
        release.check_engine_source(release.names_for("stable", "75"), "keep")
    with pytest.raises(release.Refused):
        release.check_engine_source(release.names_for("dev", "74"), "keep")
    release.check_engine_source(release.names_for("dev", "75"), "keep")
    for command in ("verify", "draft", "publish", "stable-release"):
        assert release.main(["--channel", "stable", "--build", "75", "--engine-source", "keep", command]) == 1
    assert release.main(["--channel", "dev", "--build", "75", "--engine-source", "keep", "prepare"]) == 1


@pytest.mark.parametrize("verified_has, asked", [(None, "keep"), ("keep", None)])
def test_option_must_match_verified(work, monkeypatch, verified_has, asked):
    n = release.names_for("dev", "75")
    (work / n.work).mkdir(parents=True)
    (work / n.work / "verified.json").write_text(
        json.dumps(dict(tag=n.tag, channel="dev", engine_source=verified_has)), encoding="utf-8")
    with pytest.raises(release.Refused, match="differs from verified.json"):
        REAL_LOAD_VERIFIED(n, work, lambda a, c: pytest.fail("no command expected"), asked)
