"""The host reports evidence and remains useful without the local API."""
from io import BytesIO
import json
import unittest
from unittest.mock import patch

from app.scripts import scan_warhammer_mods as host
from app.services.patch_notes.local_mods import LocalMod, Scan
from app.services.patch_notes.mod_audit import audit
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.workshop import PAGE


def source(n, *lines, **kwargs):
    return Source("mod", f"mod:{n}", f"Mod {n}", PAGE + str(n), "Author", "2026-10-13", list(lines), **kwargs)


def pack(n, position=None, **kwargs):
    return LocalMod(f"mod:{n}", f"p{n}.pack", position is not None, position, **kwargs)


class AuditTests(unittest.TestCase):
    def check(self, rows, sources=(), files=None, **kwargs):
        result = audit(Scan(rows, **kwargs), {s.key: s for s in sources}, "9.0.6", files or {})
        self.kinds = [issue["kind"] for issue in result["issues"]]
        return result

    def test_pack_and_workshop_dependencies_do_not_impose_a_universal_order(self):
        rows = [pack(1, 1, dependencies=["p2.pack", "no.pack", "core.pack"]),
                pack(2, 2), pack(3), pack(4, dependencies=["hidden.pack"])]
        a = source(1, requirements={"Required": PAGE + "3", "Missing": PAGE + "5"})
        result = self.check(rows, [a], vanilla=["core.pack"], previous=["p1.pack", "p2.pack"])
        self.assertCountEqual(self.kinds, ["missing", "missing", "disabled", "dependency"])
        self.assertTrue(result["previousMatch"])
        self.assertEqual(result["pairs"], dict(checked=1, confirmed=1, unknown=0))
        self.assertFalse(any("hidden" in str(i) or "core" in str(i) for i in result["issues"]))

    def test_only_explicit_requirements_count_as_dependencies_in_launcher_notes(self):
        body = f"Requires [url={PAGE}3]Parent[/url]\nOptional: [url={PAGE}4]Extra[/url]"
        self.check([pack(1, 1, short=body), pack(3)])
        self.assertEqual(self.kinds, ["disabled"])

    def test_explicit_orders_with_reverse_direction_aliases_and_uncertainty(self):
        rows = [pack(1, 2), pack(2, 1)]
        for text in ("Load this mod above Atlas.", "Load Atlas after this mod.", "请将本模组放在Atlas之前。"):
            with self.subTest(text=text):
                result = self.check(rows, [source(1, text), source(2, aliases=["Atlas"])])
                self.assertEqual(self.kinds, ["order"])
                self.assertEqual(result["issues"][0]["evidence"], text)
        self.check(rows, [source(1, "Do not load this mod above Atlas.", "Load after Atlas if needed."),
                          source(2, aliases=["Atlas"])])
        self.assertEqual(self.kinds, [])
        result = self.check([pack(1, 2, short="[h1]注意：mod排序最上面[/h1]"), pack(2, 1)],
                            previous=["p1.pack", "p2.pack"])
        self.assertEqual(self.kinds, ["order"])
        self.assertFalse(result["previousMatch"])

    def test_conflict_and_outdated_are_separate_and_stale_notes_are_not_evidence(self):
        rows = [pack(1, 1), pack(2, 2), pack(3, 3)]
        result = self.check(rows, [source(2, "Incompatible with Mod 1.", "Updated for 8.0.1", version="8.0.1"),
                                   source(3, "Compatible with Mod 2.", stale=True), source(1)])
        self.assertEqual(self.kinds, ["conflict", "outdated"])
        self.assertEqual(result["issues"][0]["url"], PAGE + "2")
        self.assertEqual(result["pairs"]["unknown"], 2)

    def test_preserves_compatibility_and_patch_evidence(self):
        for line, kind in (("Compatible with Mod 2.", "compatible"), ("Mod 2 requires a patch.", "patch")):
            with self.subTest(line=line):
                self.check([pack(1, 1), pack(2, 2)], [source(1, line), source(2)])
                self.assertEqual(self.kinds, [kind])

    def test_unresolved_duplicates_and_shared_scripts_are_not_confirmed_conflicts(self):
        rows = [pack(1, 1, dependencies=["p3.pack"]), pack(2, 2), pack(3), LocalMod("local:p3.pack", "P3.pack")]
        paths = {f"script/{n}.lua": ["p1.pack", "p2.pack"] for n in range(9)}
        result = self.check(rows, files=paths)
        self.assertCountEqual(self.kinds, ["duplicate", "unknown", "overlap"])
        self.assertEqual(result["pairs"]["confirmed"], 1)
        self.assertIsNone(result["previousMatch"])

    def test_bridge_only_fetches_static_local_catalog_and_never_emits_private_fields(self):
        scan = Scan([pack(1, 1, short="This content is private.")])
        with patch.object(host.local_mods, "scan", return_value=scan), \
                patch.object(host.local_mods, "overrides", return_value={}), patch.object(host, "build_opener") as client:
            request = client.return_value.open
            request.return_value = BytesIO(b'{"current":"9.0.6","mods":[]}')
            result = host.report()
            request.assert_called_once_with("http://127.0.0.1:8000/api/patch-notes/sources/mods", timeout=12)
            self.assertEqual(result["current"], "9.0.6")
            self.assertNotIn("private", json.dumps(result))
            request.side_effect = TimeoutError()
            self.assertTrue(host.report()["warnings"])
            scan.status = "not_installed"
            self.assertEqual(host.report(), {"status": "not_installed"})
            self.assertEqual(request.call_count, 2)
