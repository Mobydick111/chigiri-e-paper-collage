"""Exercise the release command against an isolated repository."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class ExportSkillTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "开发 仓库"
        self.skill = self.root / "skills/chigiri-e-paper-collage"
        self.skill.mkdir(parents=True)
        self.target = self.root / "dist/chigiri-e-paper-collage"
        self.tool = self.root / "tools/export_skill.py"
        self.tool.parent.mkdir()
        shutil.copyfile(Path(__file__).resolve().parents[1] / "tools/export_skill.py", self.tool)
        self.git("init", "-q", str(self.root))
        self.files = (
            "LICENSE", "SKILL.md", "agents/openai.yaml", "requirements.txt",
            "scripts/orchestrate_generation.py", "scripts/inspect_sources.py",
            "assets/paper-backgrounds/manifest.json", "references/album-v2.md",
            "references/knowledge/entries/经验.md",
        )
        for name in self.files + ("tests/test.py", "docs/dev.md", "examples/README.md",
                                  "benchmarks/README.md", "tmp/photo.jpg", "AGENTS.md",
                                  "assets/.DS_Store", "scripts/__pycache__/test.pyc"):
            file = (self.root if name.startswith(("tests/", "benchmarks/", "docs/", "examples/")) else self.skill) / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(name, encoding="utf-8")
        (self.skill / "scripts/inspect_sources.py").chmod(0o755)
        self.git("add", "-f", ":/")
        self.git("commit", "-qm", "fixture")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=self.skill, check=True)

    def export(self, success=True):
        result = subprocess.run([sys.executable, str(self.tool)], cwd=self.root.parent,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def test_only_committed_runtime_files_and_modes(self):
        (self.skill / "SKILL.md").write_text("staged change")
        self.git("add", "SKILL.md")
        (self.skill / "references/album-v2.md").write_text("local edit")
        (self.skill / "assets/private.png").touch()
        self.export()
        actual = {p.relative_to(self.target).as_posix(): p.read_text(encoding="utf-8")
                  for p in self.target.rglob("*") if p.is_file()}
        self.assertEqual(actual, {name: name for name in self.files})
        self.assertTrue((self.target / "scripts/inspect_sources.py").stat().st_mode & 0o100)

    def test_repeat_then_replace_without_mixing_or_losing_local_files(self):
        self.export()
        self.export()
        backups = self.root / "local-archive/exports"
        self.assertFalse(backups.exists())
        (self.target / "notes.txt").write_text("my notes")
        self.git("rm", "-q", "scripts/inspect_sources.py")
        self.git("commit", "-qm", "remove helper")
        self.export()
        self.assertFalse((self.target / "scripts/inspect_sources.py").exists())
        self.assertFalse((self.target / "notes.txt").exists())
        self.assertEqual([p.read_text() for p in backups.rglob("notes.txt")], ["my notes"])

    def test_unsafe_snapshot_preserves_previous_export(self):
        self.export()
        (self.skill / "assets/link").symlink_to("../../outside")
        self.git("add", "assets/link")
        self.git("commit", "-qm", "unsafe link")
        self.assertIn("assets/link", self.export(success=False).stderr)
        self.assertEqual((self.target / "SKILL.md").read_text(), "SKILL.md")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_refuses_output_redirect(self):
        self.target.parent.symlink_to(self.skill / "assets", target_is_directory=True)
        self.export(success=False)
        self.assertFalse(self.target.exists())
