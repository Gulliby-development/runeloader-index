import json
import unittest

from indexer import build_index as b


class FakeGitHub:
    def __init__(self, files):
        self.files = files

    def json(self, path, **kw):
        import urllib.error
        raise urllib.error.HTTPError(path, 404, "nf", {}, None)

    def _request(self, url, accept=None):
        if url in self.files:
            return self.files[url]
        import urllib.error
        raise urllib.error.HTTPError(url, 404, "nf", {}, None)


def release(tag, *assets, pre=False, notes=""):
    return {"tagName": tag, "publishedAt": "2026-11-01T00:00:00Z", "isPrerelease": pre, "description": notes,
            "releaseAssets": {"nodes": [{"name": n, "size": 10, "downloadCount": 5,
                                         "downloadUrl": "https://github.com/o/Quester/releases/download/%s/%s" % (tag, n)}
                                        for n in assets]}}


class Check(unittest.TestCase):
    def test_entry_with_release_json_toc_and_readme(self):
        rj = {"releases": [{"filename": "Quester-2.0.zip", "version": "2.0", "nolib": False,
                            "metadata": [{"flavor": "forever"}]}]}
        latest = release("v2.0", "Quester-2.0.zip", "release.json", notes="## Changes\n- Fixed **bug**")
        node = {"nameWithOwner": "o/Quester", "name": "Quester", "description": "Quests", "stargazerCount": 7,
                "isArchived": False, "isFork": False, "owner": {"login": "o"}, "defaultBranchRef": {"name": "main"},
                "repositoryTopics": {"nodes": [{"topic": {"name": "wow-addon"}}, {"topic": {"name": "quests"}}]},
                "latestRelease": latest,
                "releases": {"nodes": [release("v2.1-beta", "Quester-2.1-classic.zip", pre=True), latest]}}
        gh = FakeGitHub({
            "https://github.com/o/Quester/releases/download/v2.0/release.json": json.dumps(rj),
            "https://raw.githubusercontent.com/o/Quester/main/Quester/Quester_Forever.toc":
                "## Title: Quester\n## Notes: Quest helper\n## X-Curse-Project-ID: 42\n",
            "https://raw.githubusercontent.com/o/Quester/main/README.md": "# Quester\n\nHelps with quests.\n",
        })
        c = b.Candidate("o/Quester")
        c.reasons.add("toc")
        c.toc_paths.append("Quester/Quester_Forever.toc")
        e, = b.check(gh, c, node, {})
        self.assertEqual(e["version"], "2.0")
        self.assertTrue(e["verified"])
        self.assertEqual(e["summary"], "Quest helper")
        self.assertEqual(e["ids"], {"curseforge": "42"})
        self.assertEqual(e["folders"], ["Quester"])
        self.assertEqual(e["category"], "quests")
        self.assertEqual(e["description"], "Helps with quests.")
        self.assertIn("• Fixed bug", e["changelog"])
        self.assertEqual([r["tag"] for r in e["releases"]], ["v2.0"])   # the beta has no Forever build

    def test_gamepad_tag_from_list_and_rule(self):
        e = {"repo": "o/Bags", "name": "Bags", "summary": "Bag slots", "topics": []}
        b.tag(e, {"o/bags": True})
        self.assertEqual(e["tags"], ["gamepad"])
        e = {"repo": "o/Pad", "name": "Pad", "summary": "Gamepad wheels", "topics": [], "tags": ["gamepad"]}
        b.tag(e, {"o/pad": False})   # "-o/Pad" in gamepad.txt wins over the rule
        self.assertNotIn("tags", e)
        e = {"repo": "o/Deck", "name": "Deck", "summary": "Presets", "topics": ["steam-deck"]}
        b.tag(e, {})
        self.assertEqual(e["tags"], ["gamepad"])

    def test_gamepad_list_file(self):
        import os, tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("# comment\nseblindfors/ConsolePort\n-o/RaidLootController  # not a gamepad\n\n")
        try:
            self.assertEqual(b.load_gamepad(f.name), {"seblindfors/consoleport": True, "o/raidlootcontroller": False})
        finally:
            os.remove(f.name)

    def module_node(self, *rels):
        return {"nameWithOwner": "o/Pack", "name": "Pack", "description": "", "stargazerCount": 1,
                "isArchived": False, "isFork": False, "owner": {"login": "o"}, "defaultBranchRef": {"name": "main"},
                "repositoryTopics": {"nodes": []}, "latestRelease": rels[0], "releases": {"nodes": list(rels)}}

    def test_module_repo_lists_core_and_modules(self):
        camp = release("Camp-v0.1.0", "Pack_Camp-0.1.0.zip")
        node = self.module_node(camp, release("Wheel-v0.2.0", "Pack_Wheel-0.2.0.zip"),
                                release("Core-v0.8.0", "Pack-0.8.0.zip"), release("Wheel-v0.1.0", "Pack_Wheel-0.1.0.zip"))
        c = b.Candidate("o/Pack")
        c.reasons.add("toc")
        c.toc_paths.append("Pack/Pack_Forever.toc")
        got = b.check(FakeGitHub({}), c, node, {})
        self.assertEqual([(e.get("module"), e["file"]) for e in got],
                         [(None, "Pack-0.8.0.zip"), ("Camp", "Pack_Camp-0.1.0.zip"), ("Wheel", "Pack_Wheel-0.2.0.zip")])
        self.assertEqual([r["tag"] for r in got[2]["releases"]], ["Wheel-v0.2.0", "Wheel-v0.1.0"])
        self.assertEqual([b.entry_key(e) for e in got], ["o/pack", "o/pack#camp", "o/pack#wheel"])
        self.assertEqual(got[1]["name"], "Pack: Camp")

    def test_several_zips_take_the_one_of_the_repo(self):
        rel = release("R7.2", "Pack-Extra-R7.2.zip", "Pack-R7.2.zip")
        c = b.Candidate("o/Pack")
        c.reasons.add("toc")
        c.toc_paths.append("Pack/Pack_Forever.toc")
        e, = b.check(FakeGitHub({}), c, self.module_node(rel), {})
        self.assertEqual((e["file"], e["verified"], e["releases"][0]["file"]), ("Pack-R7.2.zip", False, "Pack-R7.2.zip"))

    def test_module_repo_core_reads_its_own_toc(self):
        # every folder's TOC sits at the same depth; the shortest path names a module, not the core
        node = self.module_node(release("XP-v1.0.0", "Kit-XP-1.0.0-forever.zip"),
                                release("Core-v1.2.0", "Kit-Core-1.2.0-forever.zip"))
        node["name"] = "kit"
        raw = "https://raw.githubusercontent.com/o/Pack/main/"
        gh = FakeGitHub({raw + "Kit-XP/Kit-XP.toc": "## Title: Kit-XP\n## Notes: XP per hour\n",
                         raw + "Kit-Core/Kit-Core.toc": "## Title: Kit-Core\n## Notes: The hub\n"})
        c = b.Candidate("o/Pack")
        c.reasons.add("toc")
        c.toc_paths.append("Kit-XP/Kit-XP.toc")
        core = b.check(gh, c, node, {})[0]
        self.assertNotIn("module", core)
        self.assertEqual((core["name"], core["summary"], core["folders"]), ("Kit-Core", "The hub", ["Kit-Core"]))
        self.assertEqual(b.core_folder("Gulli-Toolkit-1.20.0-forever.zip"), "Gulli-Toolkit")
        self.assertEqual(b.core_folder("Pack-v0.8.0.zip"), "Pack")

    def test_module_repo_without_core_lists_each_module(self):
        node = self.module_node(release("Camp-v0.1.0", "Pack_Camp-0.1.0.zip"), release("Wheel-v0.2.0", "Pack_Wheel-0.2.0.zip"))
        c = b.Candidate("o/Pack")
        c.reasons.add("toc")
        self.assertEqual([e["module"] for e in b.check(FakeGitHub({}), c, node, {})], ["Camp", "Wheel"])

    def test_requires_links_entries_by_folder(self):
        core = {"repo": "o/Pack", "folders": ["Pack"], "_deps": []}
        wheel = {"repo": "o/Pack", "module": "Wheel", "folders": ["Pack_Wheel"], "_deps": ["Pack"]}
        fork = {"repo": "x/Pack", "folders": ["Pack"], "_deps": []}
        lone = {"repo": "z/Thing", "folders": ["Thing"], "_deps": ["Pack", "Missing"]}
        b.link_requires([core, wheel, fork, lone])
        self.assertEqual(wheel["requires"], ["o/pack"])        # its own repo wins over the fork
        self.assertNotIn("requires", lone)                    # two repos ship Pack: left unresolved
        self.assertNotIn("_deps", core)

    def test_discontinued_marks(self):
        import os, tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("# c\no/Ding f/Polestar   # CurseForge page\no/Mod f/Pack#Wheel\n-o/Fine\no/Gone\n")
        try:
            ended = b.load_ended(f.name)
        finally:
            os.remove(f.name)
        self.assertEqual(ended, {"o/ding": "f/Polestar", "o/mod": "f/Pack#Wheel", "o/fine": False, "o/gone": ""})
        e = {"repo": "o/Ding", "name": "Ding!", "summary": "Guides"}
        b.mark_ended(e, ended, False, {}, "")
        self.assertEqual((e["discontinued"], e["successor"]), ("listed", "f/Polestar"))
        e = {"repo": "o/Old", "name": "Old", "summary": ""}
        b.mark_ended(e, ended, True, {}, "# Old\n\nThis addon is no longer maintained, use https://github.com/n/New\n")
        self.assertEqual((e["discontinued"], e["successor"]), ("archived", "n/New"))
        self.assertIn("no longer maintained", e["discontinued_note"])
        e = {"repo": "o/Fine", "name": "Fine", "summary": "Fine is deprecated", "discontinued": "notice"}
        b.mark_ended(e, ended, False, {}, "")    # "-o/Fine" wins over the rule
        self.assertNotIn("discontinued", e)
        e = {"repo": "o/Kept", "name": "Kept", "summary": "", "discontinued": "archived"}
        b.mark_ended(e, ended)                   # --tags-only keeps an earlier automatic mark
        self.assertEqual(e["discontinued"], "archived")

    def test_successor_must_be_listed(self):
        a = {"repo": "o/Ding", "successor": "F/Polestar"}
        b2 = {"repo": "o/X", "successor": "z/Missing"}
        c = {"repo": "o/Y", "successor": "f/pack#wheel"}
        listed = [a, b2, c, {"repo": "f/Polestar"}, {"repo": "f/Pack", "module": "Wheel"}]
        b.link_successors(listed)
        self.assertEqual(a["successor"], "f/polestar")
        self.assertNotIn("successor", b2)
        self.assertEqual(c["successor"], "f/pack#wheel")

    def test_archived_repo_stays_listed(self):
        rj = {"releases": [{"filename": "Quester-2.0.zip", "version": "2.0", "metadata": [{"flavor": "forever"}]}]}
        latest = release("v2.0", "Quester-2.0.zip", "release.json")
        node = {"nameWithOwner": "o/Quester", "name": "Quester", "description": "Quests", "isArchived": True,
                "isFork": False, "owner": {"login": "o"}, "latestRelease": latest, "releases": {"nodes": [latest]}}
        gh = FakeGitHub({"https://github.com/o/Quester/releases/download/v2.0/release.json": json.dumps(rj)})
        c = b.Candidate("o/Quester")
        c.reasons.add("topic")
        e, = b.check(gh, c, node, {})
        self.assertEqual(e["discontinued"], "archived")

    def test_no_forever_build(self):
        node = {"nameWithOwner": "o/X", "name": "X", "isArchived": False, "isFork": False,
                "latestRelease": release("1", "X-classic.zip"), "releases": {"nodes": []}}
        c = b.Candidate("o/X")
        c.reasons.add("topic")
        self.assertEqual(b.check(FakeGitHub({}), c, node, {}), [])


class ModuleReleases(unittest.TestCase):
    """GitHub's release list of a big module repo lags behind; refs/tags fills in the newest releases."""

    def test_newer_tags_only_newest_of_a_group_past_the_list(self):
        got = b.newer_tags(["Core-v1.61.0", "Writ-v1.8.0", "Chores-v1.15.8"],
                           ["Core-v1.61.0", "Writ-v1.8.0", "Writ-v1.9.0", "Writ-v1.7.0", "Chores-v1.16.0", "Chores-v1.15.9",
                            "Treasury-v1.7.0", "bundle"], "gulli-toolkit")
        self.assertEqual(got, ["Chores-v1.16.0", "Treasury-v1.7.0", "Writ-v1.9.0"])

    def test_module_releases_reads_the_missing_release_by_tag(self):
        class GH:
            def json(self, path, **kw):
                if "/releases?" in path:
                    return [{"tag_name": "Core-v1", "assets": []}, {"tag_name": "Writ-v1.8.0", "assets": []}]
                if path.endswith("/git/matching-refs/tags"):
                    return [{"ref": "refs/tags/Core-v1"}, {"ref": "refs/tags/Writ-v1.8.0"}, {"ref": "refs/tags/Writ-v1.9.0"}]
                if path.endswith("/releases/tags/Writ-v1.9.0"):
                    return {"tag_name": "Writ-v1.9.0", "assets": [{"name": "w.zip", "browser_download_url": "u"}]}
                raise AssertionError(path)
        got = b.module_releases(GH(), "o/gulli-toolkit")
        self.assertEqual([r["tagName"] for r in got], ["Core-v1", "Writ-v1.8.0", "Writ-v1.9.0"])
        self.assertEqual(got[2]["releaseAssets"]["nodes"][0]["name"], "w.zip")


class Discover(unittest.TestCase):
    def test_keeps_earlier_candidates_when_search_fails(self):
        class NoSearch:
            last_total = 0

            def search(self, kind, q, max_pages=10):
                return iter(())
        known = {"o/a": {"repo": "o/A", "reasons": ["toc"], "toc_paths": ["A/A_Forever.toc"]}}
        found = b.discover(NoSearch(), ["s/Seed"], known)
        self.assertEqual(sorted(c.repo for c in found.values()), ["o/A", "s/Seed"])
        self.assertEqual(found["o/a"].toc_paths, ["A/A_Forever.toc"])
        self.assertEqual(b.remember(found), {"o/a": {"repo": "o/A", "reasons": ["toc"], "toc_paths": ["A/A_Forever.toc"]}})


class Select(unittest.TestCase):
    def test_listed_addons_come_first_and_skip_the_limit(self):
        found = {}
        for r, why in (("n/New1", "toc"), ("n/New2", "packager"), ("o/Old", "packager")):
            found[r.lower()] = b.Candidate(r)
            found[r.lower()].reasons.add(why)
        listed = {"o/old": {"repo": "o/Old"}, "o/lost": {"repo": "o/Lost", "found_by": ["toc"]}}
        got = [c.repo for c in b.select(found, listed, 1)]
        self.assertEqual(got, ["o/Lost", "o/Old", "n/New1"])


class Fetch(unittest.TestCase):
    """GitHub answers a heavy query in part: the repos an error names are asked again."""

    class Partial:
        def __init__(self, bad):
            self.bad, self.queries = bad, []

        def graphql(self, q, errors=None):
            import re
            self.queries.append(q)
            names = re.findall(r'(r\d+): repository\(owner: "[^"]*", name: "([^"]*)"\)', q)
            data = {}
            for alias, name in names:
                if name in self.bad and (len(names) > 1 or self.bad[name] == "always"):
                    data[alias] = {"nameWithOwner": "o/" + name, "latestRelease": None}
                    if errors is not None:
                        errors.append({"type": "RESOURCE_LIMITS_EXCEEDED", "path": [alias, "latestRelease"],
                                       "message": "Resource limits for this query exceeded."})
                else:
                    data[alias] = {"nameWithOwner": "o/" + name, "latestRelease": {"tagName": "v1"}}
            return data

    def test_partial_repos_are_asked_again(self):
        gh = self.Partial({"B": "once"})
        cands = [b.Candidate("o/" + n) for n in "ABCD"]
        failed = set()
        out = b.fetch_repos(gh, cands, failed=failed)
        self.assertEqual(sorted(out), ["o/a", "o/b", "o/c", "o/d"])
        self.assertEqual(out["o/b"]["latestRelease"], {"tagName": "v1"})
        self.assertEqual(failed, set())
        self.assertGreater(len(gh.queries), 1)

    def test_never_whole_counts_as_not_answered(self):
        gh = self.Partial({"B": "always"})
        failed = set()
        out = b.fetch_repos(gh, [b.Candidate("o/" + n) for n in "ABC"], failed=failed)
        self.assertNotIn("o/b", out)   # a null latestRelease must not read as "no release"
        self.assertEqual(failed, {"o/b"})
        self.assertIn("o/a", out)

    def test_error_without_path_asks_every_repo_again(self):
        class Whole(self.Partial):
            first = True

            def graphql(self, q, errors=None):
                data = Fetch.Partial.graphql(self, q, errors)
                if self.first and errors is not None:
                    self.first = False
                    errors.append({"type": "RESOURCE_LIMITS_EXCEEDED", "message": "limits"})
                return data
        gh = Whole({})
        failed = set()
        out = b.fetch_repos(gh, [b.Candidate("o/" + n) for n in "AB"], failed=failed)
        self.assertEqual(sorted(out), ["o/a", "o/b"])
        self.assertEqual(failed, set())


class Run(unittest.TestCase):
    def test_keeps_listed_addons_when_github_does_not_answer(self):
        import os
        import tempfile

        class Down:
            last_total = 0
            calls = 0
            search_deadline = 0

            def __init__(self, token):
                pass

            def search(self, kind, q, max_pages=10):
                return iter(())

            def graphql(self, q, errors=None):
                raise RuntimeError("graphql gave up")

        old = [{"repo": "o/A%d" % i, "url": "https://github.com/o/A%d/releases/download/v1/a.zip" % i, "stars": i,
                "found_by": ["toc"]} for i in range(30)]
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "index.json"), "w") as f:
                json.dump({"addons": old}, f)
            real_gh, real_zip, env = b.GitHub, b.zip_meta, os.environ.get("GITHUB_TOKEN")
            b.GitHub, b.zip_meta = Down, lambda e, cache, out: None
            os.environ["GITHUB_TOKEN"] = "t"
            try:
                rc = b.main(["--out", d, "--seeds", os.path.join(d, "none.txt"), "--search-minutes", "0"])
            finally:
                b.GitHub, b.zip_meta = real_gh, real_zip
                if env is None:
                    del os.environ["GITHUB_TOKEN"]
                else:
                    os.environ["GITHUB_TOKEN"] = env
            self.assertEqual(rc, 0)
            with open(os.path.join(d, "index.json")) as f:
                self.assertEqual(json.load(f)["count"], 30)

    def test_run_without_time_publishes_and_goes_on_next_time(self):
        import os
        import re
        import tempfile
        from unittest import mock
        checked = []

        class Up:
            last_total = calls = 0

            def __init__(self, token):
                pass

            def search(self, kind, q, max_pages=10):
                return iter(())

            def graphql(self, q, errors=None):
                return {a: {"nameWithOwner": "o/" + n} for a, n in
                        re.findall(r'(r\d+): repository\(owner: "o", name: "([^"]*)"\)', q)}

        def check(gh, c, *a):
            checked.append(c.repo)
            return [{"repo": c.repo, "url": "u/%s/a.zip" % c.repo, "stars": 0, "found_by": ["toc"]}]
        old = [{"repo": "o/A%d" % i, "url": "u/o/A%d/a.zip" % i, "stars": 0, "found_by": ["toc"]} for i in range(30)]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(b, "GitHub", Up), mock.patch.object(b, "check", check), \
                mock.patch.object(b, "zip_meta", lambda e, cache, out: True), mock.patch.dict(os.environ, GITHUB_TOKEN="t"), \
                mock.patch.object(b, "WORKERS", 1):
            def run(minutes):
                rc = b.main(["--out", d, "--seeds", os.path.join(d, "none.txt"), "--search-minutes", "0", "--minutes", minutes])
                with open(os.path.join(d, "index.json")) as f, open(os.path.join(d, "state.json")) as g:
                    return rc, json.load(f)["count"], json.load(g)
            with open(os.path.join(d, "index.json"), "w") as f:
                json.dump({"addons": old}, f)
            rc, count, state = run("-1")
            self.assertEqual((rc, count, checked), (0, 30, []))
            self.assertIn("o/a29", state["late"])
            state["late"] = ["o/a7"]
            with open(os.path.join(d, "state.json"), "w") as f:
                json.dump(state, f)
            rc, count, state = run("5")
            self.assertEqual((rc, count, state["late"], checked[0]), (0, 30, [], "o/A7"))


class CheckAll(unittest.TestCase):
    """Repos are checked side by side and inside the run's time, and no listed addon is lost on the way."""

    def run_all(self, fn, n=20, deadline=None, failed=()):
        import time
        cands = [b.Candidate("o/A%d" % i) for i in range(n)]
        nodes = {c.repo.lower(): {"name": "A"} for c in cands if c.repo.lower() not in failed}
        last = {c.repo.lower(): [{"repo": c.repo, "tag": "old"}] for c in cands if c.repo != "o/A1"}   # A1 is new
        real, b.check = b.check, fn
        try:
            return b.check_all(None, cands, nodes, set(failed), last, {}, {}, {}, deadline or time.time() + 60)
        finally:
            b.check = real

    def test_side_by_side_in_order(self):
        import threading
        both = threading.Barrier(2, timeout=10)   # breaks unless two checks run at the same time

        def fn(gh, c, *a):
            both.wait()
            return [{"repo": c.repo, "tag": "new"}]
        addons, errors, kept, late = self.run_all(fn)
        self.assertEqual([e["repo"] for e in addons], ["o/A%d" % i for i in range(20)])
        self.assertEqual({e["tag"] for e in addons}, {"new"})
        self.assertEqual((errors, kept, late), (0, 0, []))

    def test_time_is_up_keeps_the_last_entries(self):
        def fn(gh, c, *a):
            raise AssertionError("checked after the time was up")
        addons, errors, kept, late = self.run_all(fn, deadline=1)
        self.assertEqual((len(addons), errors, kept, len(late)), (19, 0, 19, 20))   # all but the new A1

    def test_error_out_of_time_and_unanswered_keep_the_last_entries(self):
        def fn(gh, c, *a):
            if c.repo == "o/A2":
                raise ValueError("odd repo")
            if c.repo == "o/A3":
                raise b.OutOfTime("wait")
            return [] if c.repo == "o/A5" else [{"repo": c.repo, "tag": "new"}]
        addons, errors, kept, late = self.run_all(fn, failed=("o/a4",))
        self.assertEqual([e["repo"] for e in addons if e["tag"] == "old"], ["o/A2", "o/A3", "o/A4"])
        self.assertNotIn("o/A5", [e["repo"] for e in addons])   # answered without a Forever build: gone
        self.assertEqual((errors, kept, late), (1, 3, ["o/a3"]))


class RawFiles(unittest.TestCase):
    def error(self, code, headers=None):
        import urllib.error
        return urllib.error.HTTPError("u", code, "x", headers or {}, None)

    def test_only_a_missing_file_reads_as_none(self):
        import urllib.error

        class GH:
            def _request(self, url, accept=None):
                raise self.ex
        gh = GH()
        gh.ex = self.error(404)
        self.assertIsNone(b.read_raw(gh, "u"))
        for ex in (self.error(429), self.error(503), urllib.error.URLError("reset")):
            gh.ex = ex
            with self.assertRaises(urllib.error.URLError):
                b.read_raw(gh, "u")

    def test_a_limit_past_the_deadline_is_not_waited_for(self):
        import time
        from unittest import mock
        gh = b.GitHub("t")
        gh.deadline = time.time() + 5
        for headers in ({"Retry-After": "60"}, {}):
            with mock.patch("urllib.request.urlopen", side_effect=self.error(429, headers)), mock.patch("time.sleep") as sleep:
                with self.assertRaises(b.OutOfTime):
                    gh._request("https://raw.githubusercontent.com/o/A/main/README.md")
                sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
