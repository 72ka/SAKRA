"""Příkazová řádka: výpis s češtinou i do výstupu, který ji neumí (Windows: roura v cp1252, CI)."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

KOREN = Path(__file__).resolve().parents[1]


class Cli(unittest.TestCase):
    def _spust(self, *argv):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONPATH=os.pathsep.join(
            [str(KOREN)] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]))
        return subprocess.run([sys.executable, "-m", "sakra", *argv], capture_output=True, env=env, timeout=120)

    def test_verze_a_napoveda_v_cp1252(self):
        for argv in (["--version"], ["analyzuj", "--help"]):
            with self.subTest(argv=argv):
                r = self._spust(*argv)
                self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-500:])
                self.assertIn("Heřman" if argv == ["--version"] else "nahrávky", r.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
