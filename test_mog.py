import json
import os
from contextlib import chdir
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import mog


class Launcher(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, {"EULA": "true"}, clear=True))
        self.pack = dict(id=8830760, fileName="MoG(server) - b1.5.zip", fileDate="2026-09-07",
                         releaseType=2, downloadUrl="https://example.org/server.zip")
        self.stable = dict(self.pack, id=1, fileName="MoG Server - 1.4.zip",
                           fileDate="2026-07-07", releaseType=1)
        self.archive("Myth of Grit (server) - beta/", "old")
        self.fetch = self.enterContext(patch.object(mog, "fetch", side_effect=self.request))
        self.java = self.enterContext(patch.object(os, "execvp"))

    def archive(self, prefix, mod):
        with zipfile.ZipFile("source.zip", "w") as z:
            folder = "libraries/net/neoforged/neoforge/21.1.250/"
            z.writestr(prefix + "run.sh", f'java @user_jvm_args.txt @{folder}unix_args.txt "$@"')
            z.writestr(prefix + folder + "unix_args.txt", "-p libraries/test.jar")
            z.writestr(prefix + folder + "neoforge-21.1.250-server.jar", "test")
            z.writestr(prefix + "libraries/test.jar", "test")
            z.writestr(prefix + f"mods/{mod}.jar", "test")
            z.writestr(prefix + "config/mod.toml", mod)
            z.writestr(prefix + "world/level.dat", "never install")
            z.writestr(prefix + "server.properties", "difficulty=hard\n")
            z.writestr(prefix + "user_jvm_args.txt", "-Xms4G -Xmx12G")
            z.writestr(prefix + "eula.txt", "eula=false")
        self.pack["fileLength"] = Path("source.zip").stat().st_size

    def request(self, url, dest=None, key=None):
        if url.startswith(mog.API):
            self.assertEqual(key, "secret")
            return {"data": [self.pack, self.stable]}
        self.assertIsNone(key)
        shutil.copyfile("source.zip", dest)

    def start(self):
        os.environ["CURSEFORGE_API_KEY"] = "secret"
        mog.main()
        self.assertNotIn("CURSEFORGE_API_KEY", os.environ)

    def test_channels_and_linked_files(self):
        api = Mock(side_effect=[{"data": [self.pack], "pagination": {"totalCount": 2}},
                                {"data": [self.stable]}])
        self.assertEqual(mog.latest(api, "stable"), self.stable)
        parent = dict(self.pack, fileName="MoG - b1.5.zip", id=42, serverPackFileId=8830760)
        api = Mock(side_effect=[{"data": [parent]}, {"data": self.pack}])
        self.assertEqual(mog.latest(api, "beta"), self.pack)
        api.assert_called_with("/8830760")

    def test_restart_repair_and_offline(self):
        self.start()
        self.assertFalse(Path("world").exists())
        self.assertIn("difficulty=hard", Path("server.properties").read_text())
        self.assertEqual(Path("eula.txt").read_text(), "eula=true\n")
        self.java.assert_called_with("java", ["java", "@user_jvm_args.txt",
            "@libraries/net/neoforged/neoforge/21.1.250/unix_args.txt", "nogui"])
        self.fetch.reset_mock()
        self.start()
        self.assertEqual(self.fetch.call_count, 1)
        Path("libraries/test.jar").unlink()
        self.start()
        self.assertTrue(Path("libraries/test.jar").exists())
        self.fetch.reset_mock()
        os.environ["AUTO_UPDATE"] = "false"
        mog.main()
        self.fetch.assert_not_called()

    def test_update_and_bad_download(self):
        self.start()
        Path("world").mkdir()
        Path("world/level.dat").write_text("save")
        Path("ops.json").write_text("[]")
        Path("server.properties").write_text("difficulty=easy\n")
        Path("config/local.toml").touch()
        self.pack.update(id=99, fileDate="2026-11-01", fileLength=3)
        with self.assertRaises(ValueError):
            self.start()
        self.assertTrue(Path("mods/old.jar").exists())
        self.assertEqual(json.loads(mog.STAMP.read_text())["id"], 8830760)
        self.archive("", "new")
        os.environ.update(JVM_OPTS="-Xms2G -Xmx8G", MOTD="My server")
        self.start()
        self.assertFalse(Path("mods/old.jar").exists())
        self.assertTrue(Path("mods/new.jar").exists())
        self.assertEqual(Path("world/level.dat").read_text(), "save")
        self.assertEqual(Path("ops.json").read_text(), "[]")
        self.assertEqual(Path("config/mod.toml").read_text(), "new")
        self.assertTrue(Path("config/local.toml").exists())
        self.assertEqual(Path("server.properties").read_text(),
                         "difficulty=easy\nserver-port=25565\nmotd=My server\n")
        self.assertEqual(self.java.call_args.args[1][1:3], ["-Xms2G", "-Xmx8G"])

    def test_rollback(self):
        self.start()
        self.pack.update(id=99, fileDate="2026-11-01")
        self.archive("", "new")
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.start()
        self.assertTrue(Path("mods/old.jar").exists())
        self.assertFalse(Path("mods/new.jar").exists())

    def test_eula(self):
        os.environ.clear()
        with self.assertRaises(SystemExit):
            mog.main()
        self.fetch.assert_not_called()
