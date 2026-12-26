"""A miniature multi-library Steam install. Tests never consult a real game or registry."""
import json
import os
import struct
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from app.services.patch_notes.local_mods import overrides, scan, warning_text


def pack(path, *, flags=3, deps=(), files=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    dependencies = b"".join(name.encode() + b"\0" for name in deps)
    prefix = struct.pack("<IIB" if flags & 0x40 else "<IB", *([1, 2, 0] if flags & 0x40 else [1, 0]))
    index = b"".join(prefix + name.encode() + b"\0" for name in files)
    header = struct.pack("<4s6I", b"PFH5", flags, len(deps), len(dependencies), len(files), len(index), 0)
    path.write_bytes(header + dependencies + index + b"x" * len(files))


def mod(uuid, order=0, active=True, **extra):
    return dict(uuid=uuid, game="warhammer3", order=order, active=active, **extra)


class LocalModTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.steam = self.root / "Steam"
        self.appdata = self.root / "Roaming"
        library = self.root / "Second Library"
        apps = library / "steamapps"
        self.game = apps / "common" / "WH3"
        self.data = self.game / "data"
        self.workshop = apps / "workshop"
        self.content = self.workshop / "content" / "1142710"
        self.used = self.game / "used_mods.txt"
        ca = self.appdata / "The Creative Assembly"
        self.launcher = ca / "Launcher" / "20190104-moddata.dat"
        self.log = ca / "Warhammer3" / "logs" / "modified.log"
        self.mm = self.appdata / "wh3mm" / "config.json"
        for folder in (self.steam / "steamapps", self.data, self.content, self.launcher.parent,
                       self.log.parent, self.mm.parent):
            folder.mkdir(parents=True)
        (self.steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders" { "1" { "path" ' + json.dumps(str(library), ensure_ascii=False) + ' } }',
            encoding="utf-8-sig",
        )
        (apps / "appmanifest_1142710.acf").write_text('"installdir" "WH3"', encoding="utf-8")
        (self.data / "manifest.txt").write_text("vanilla.pack\t1\t1\n", encoding="utf-8")
        self.manifest("123")

    def manifest(self, *ids):
        entries = " ".join(f'"{item}" {{ "size" "4" }}' for item in ids)
        (self.workshop / "appworkshop_1142710.acf").write_text(
            '"WorkshopItemsInstalled" {' + entries + '} "WorkshopItemDetails" {"999" {}}', encoding="utf-8",
        )

    def read(self):
        return scan(steam=self.steam, appdata=self.appdata)

    def test_active_order_is_one_based_and_separate_from_previous_session(self):
        pack(self.data / "vanilla.pack", flags=4)
        pack(self.data / "release.pack", flags=1)
        pack(self.data / "implicit.pack", flags=4)
        pack(self.content / "123" / "Patch.pack", deps=("bAse.pack", "VANILLA.PACK"))
        pack(self.content / "123" / "base.pack")
        pack(self.content / "123" / "new.pack")
        pack(self.content / "123" / "movie.pack", flags=4)
        self.log.write_text("Patch.pack unknown file\nMod: Patch.pack\nMod: BASE.pack", encoding="utf-8")
        self.launcher.write_text(json.dumps([
            mod("patch.PACK", 43, name="补丁", short="注意：排序最上面", packfile=r"D:\private\123\patch.pack"),
            mod("base.pack", 8), mod("movie.pack", 3, False), mod("removed.pack", 1, False),
            {"game": "warhammer2", "active": True},
        ]), encoding="utf-8")
        result = self.read()
        rows = {row.pack: row for row in result.rows}
        self.assertEqual((result.status, result.source, result.warnings), ("ok", "launcher", []))
        self.assertEqual(set(rows), {"Patch.pack", "base.pack", "new.pack", "movie.pack", "implicit.pack"})
        self.assertEqual(rows["Patch.pack"].key, "mod:123")
        self.assertEqual(rows["Patch.pack"].title, "补丁")
        self.assertEqual(rows["Patch.pack"].short, "注意：排序最上面")
        self.assertEqual(rows["Patch.pack"].dependencies, ["base.pack", "vanilla.pack"])
        self.assertEqual(result.vanilla, ["vanilla.pack"])
        self.assertEqual(rows["base.pack"].position, 1)
        self.assertEqual(rows["Patch.pack"].position, 2)
        self.assertFalse(rows["movie.pack"].enabled)
        self.assertTrue(rows["implicit.pack"].enabled)
        self.assertEqual(rows["implicit.pack"].key, "local:implicit.pack")
        self.assertIsNone(rows["implicit.pack"].position)
        self.assertIsNone(rows["new.pack"].enabled)
        self.assertEqual(result.previous, ["patch.pack", "base.pack"])
        output = json.dumps(asdict(result))
        self.assertNotIn("private", output)
        self.assertNotIn("Second Library", output)

    def test_latest_launch_file_keeps_titles_and_ignores_external_directories(self):
        pack(self.content / "123" / "a.pack")
        pack(self.content / "123" / "b.pack")
        self.launcher.write_text(json.dumps([mod("a.pack", 0, False, name="A", short="hint")]))
        os.utime(self.launcher, (100, 100))
        self.used.write_text('add_working_directory "C:/other";\nmod "a.pack";\n', encoding="utf-8")
        result = self.read()
        self.assertEqual(result.source, "used_mods")
        first, second = result.rows
        self.assertEqual((first.title, first.short, first.enabled, first.position), ("A", "hint", True, 1))
        self.assertFalse(second.enabled)

    def test_duplicate_filenames_and_unknown_orders_are_not_guessed(self):
        pack(self.data / "a.pack")
        pack(self.content / "123" / "a.pack")
        pack(self.content / "123" / "b.pack")
        self.launcher.write_text(json.dumps([mod("a.pack"), mod("b.pack")]))
        result = self.read()
        self.assertTrue(any("同名包" in warning for warning in result.warnings))
        self.assertTrue(any("加载顺序" in warning for warning in result.warnings))
        self.assertEqual([row.enabled for row in result.rows], [None, None, True])
        self.assertTrue(all(row.position is None for row in result.rows))

    def test_unreadable_launcher_and_mismatched_workshop_manifest(self):
        self.manifest("456")
        pack(self.content / "123" / "a.pack")
        self.launcher.write_text("{")
        self.used.write_text('mod "../private.pack";')
        result = self.read()
        self.assertEqual(result.source, "none")
        self.assertEqual(len(result.rows), 1)
        self.assertIsNone(result.rows[0].enabled)
        self.assertTrue(any("安装清单" in warning for warning in result.warnings))
        self.assertTrue(any("launcher" in warning for warning in result.warnings))
        self.assertNotIn("private", json.dumps(asdict(result)))

    def test_wh3mm_presets_do_not_infer_order_from_array_positions(self):
        pack(self.content / "123" / "a.pack")
        preset = {"mods": [{"name": "A.pack", "workshopId": "123", "isEnabled": True}]}
        for values in ({"gameToCurrentPreset": {"wh3": preset}}, {"games": {"wh3": {"currentPreset": preset}}}):
            with self.subTest(config=values):
                self.mm.write_text(json.dumps(values))
                result = self.read()
                self.assertEqual(result.source, "wh3mm")
                self.assertTrue(result.rows[0].enabled)
                self.assertIsNone(result.rows[0].position)

    def test_unrelated_workshop_item_does_not_inherit_launcher_selection(self):
        pack(self.content / "123" / "a.pack")
        self.launcher.write_text(json.dumps([mod("a.pack", packfile="other/456/a.pack", name="Old")]))
        result = self.read()
        self.assertEqual(result.rows[0].title, "")
        self.assertIsNone(result.rows[0].enabled)

    def test_indexes_only_include_enabled_db_files_and_lua_in_profile_order(self):
        pack(self.content / "123" / "a.pack", files=(r"script\foo\test.lua", "db/table/a", "text.loc"))
        pack(self.content / "123" / "b.pack", flags=0x43, deps=("a.pack",),
             files=("SCRIPT/Foo/test.LUA", "db/table/b", "db/table/a", "script/bar.txt"))
        pack(self.content / "123" / "c.pack", files=("script/foo/test.lua",))
        self.launcher.write_text(json.dumps([mod("a.pack", 2), mod("b.pack", 1), mod("c.pack", 0, False)]))
        result = self.read()
        self.assertEqual(overrides(result), {
            "db/table/a": ["b.pack", "a.pack"],
            "db/table/b": ["b.pack"],
            "script/foo/test.lua": ["b.pack", "a.pack"],
        })
        self.assertEqual(result.warnings, [])

    def test_corrupt_or_oversized_indexes_never_create_partial_conflicts(self):
        pack(self.content / "123" / "good.pack", files=("db/x/a",))
        folder = self.content / "123"
        (folder / "short.pack").write_bytes(b"PFH5")
        (folder / "bad.pack").write_bytes(struct.pack("<4s6I", b"PFH5", 3, 0, 0, 4, 2**31, 0))
        pack(folder / "truncated.pack", files=("db/x/a",))
        truncated = folder / "truncated.pack"
        truncated.write_bytes(truncated.read_bytes()[:-1])
        self.used.write_text("\n".join(f'mod "{p.name}";' for p in folder.iterdir()))
        result = self.read()
        self.assertEqual(overrides(result), {"db/x/a": ["good.pack"]})
        self.assertTrue(any("3 个启用包" in warning for warning in result.warnings))

    def test_absent_installation_is_separate_from_an_empty_inventory(self):
        with patch("app.services.patch_notes.local_mods._steam_root", return_value=None):
            self.assertEqual(scan().status, "no_steam")
        self.assertEqual(scan(steam=self.root, appdata=self.appdata).status, "not_installed")
        result = self.read()
        self.assertEqual((result.status, result.rows), ("ok", []))

    def test_bilingual_warnings_keep_numbers_sources_and_a_fallback(self):
        for message, fragment in (
            ("2 个启用包的文件索引无法读取，同名文件检查可能不完整。", "2"),
            ("无法读取 wh3mm 的 Mod 清单。", "wh3mm"),
            ("启用状态与顺序取自上次生成的 my_mods.txt。", "my_mods.txt"),
            ("清单中有已启用的包未在磁盘找到。", "enabled"),
            ("暂时无法解析", "checks"),
        ):
            value = warning_text(message)
            self.assertEqual(value["zh"], message)
            self.assertIn(fragment, value["en"])
