"""Offline tests for the bulk source archive downloader."""
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.fetch_procurement_archive import extract_required_csvs, run


def make_archive(path: Path, members: list[tuple[str, bytes]]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, content in members:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


class ArchiveTests(unittest.TestCase):
    def test_extracts_only_required_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_archive(folder / "sample.tar.gz", [
                ("data/main.csv", b"ocid\na\n"),
                ("data/awards.csv", b"main_ocid\na\n"),
                ("data/extra.csv", b"ignore\n"),
            ])
            info = extract_required_csvs(folder / "sample.tar.gz", folder)
            self.assertEqual(set(info), {"main.csv", "awards.csv"})
            self.assertEqual((folder / "main.csv").read_bytes(), b"ocid\na\n")
            self.assertFalse((folder / "extra.csv").exists())

    def test_rejects_missing_required_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_archive(folder / "sample.tar.gz", [("main.csv", b"ocid\na\n")])
            with self.assertRaisesRegex(ValueError, "missing required"):
                extract_required_csvs(folder / "sample.tar.gz", folder)

    def test_rejects_duplicate_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_archive(folder / "sample.tar.gz", [
                ("a/main.csv", b"ocid\na\n"),
                ("b/main.csv", b"ocid\nb\n"),
                ("awards.csv", b"main_ocid\na\n"),
            ])
            with self.assertRaisesRegex(ValueError, "Multiple archive members"):
                extract_required_csvs(folder / "sample.tar.gz", folder)

    def test_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            make_archive(folder / "sample.tar.gz", [
                ("../main.csv", b"ocid\na\n"),
                ("awards.csv", b"main_ocid\na\n"),
            ])
            with self.assertRaisesRegex(ValueError, "Unsafe archive"):
                extract_required_csvs(folder / "sample.tar.gz", folder)

    def test_run_does_not_overwrite_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "2025"
            folder.mkdir()
            with self.assertRaisesRegex(ValueError, "already exists"):
                run(2025, folder)

    def test_run_records_source_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "source.tar.gz"
            make_archive(sample, [
                ("main.csv", b"ocid\na\n"),
                ("awards.csv", b"main_ocid\na\n"),
            ])
            def fake_fetch(_url, target):
                target.write_bytes(sample.read_bytes())
            with patch("scripts.fetch_procurement_archive.fetch_archive", side_effect=fake_fetch):
                report = run(2025, root / "2025")
            self.assertIn("archive_sha256", report)
            self.assertTrue((root / "2025" / "source_manifest.json").exists())
            self.assertTrue((root / "2025" / "2025.csv.tar.gz").exists())


if __name__ == "__main__":
    unittest.main()
