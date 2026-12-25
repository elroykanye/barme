#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from verify_release_promotion import ContractError, sha256, verify  # noqa: E402


SOURCE = "a" * 40
TREE = "b" * 40
BUNDLE_ID = "12345"
BUNDLE_DIGEST = "sha256:" + "c" * 64
QUALIFICATION_ID = "67890"
QUALIFICATION_DIGEST = "sha256:" + "d" * 64
VERSION = "1.2.0"
IMAGE_DIGEST = "sha256:" + "e" * 64


class PromotionContractTest(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path]:
        bundle = root / "bundle"
        qualification_dir = root / "qualification"
        bundle.mkdir()
        qualification_dir.mkdir()
        (bundle / "barmed-linux-x86_64").write_bytes(b"synthetic-barmed")
        (bundle / "barme-image-linux-amd64.oci.tar").write_bytes(b"synthetic-oci")
        provenance = {
            "source_sha": SOURCE,
            "source_tree_sha": TREE,
            "version": VERSION,
            "image_digest": IMAGE_DIGEST,
            "image_tag": f"barme:qualification-{VERSION}-{SOURCE[:12]}",
        }
        (bundle / "provenance.json").write_text(
            json.dumps(provenance, sort_keys=True) + "\n"
        )
        files = {
            name: sha256(bundle / name)
            for name in (
                "barmed-linux-x86_64",
                "barme-image-linux-amd64.oci.tar",
                "provenance.json",
            )
        }
        (bundle / "SHA256SUMS").write_text(
            "".join(f"{digest}  {name}\n" for name, digest in files.items())
        )
        (qualification_dir / "runtime-receipt.json").write_text(
            json.dumps({"result": "PASS", "synthetic": True}) + "\n"
        )
        (qualification_dir / "teardown.txt").write_text(
            "RUNTIME_TEARDOWN=PASS container_absent=1 listener_absent=1\n"
        )
        qualification = {
            "result": "PASS",
            "source_sha": SOURCE,
            "source_tree_sha": TREE,
            "version": VERSION,
            "bundle_artifact_id": BUNDLE_ID,
            "bundle_artifact_digest": BUNDLE_DIGEST,
            "image_digest": IMAGE_DIGEST,
            "file_sha256": files,
            "checks": {
                "checksum_replay": True,
                "binary_version": True,
                "oci_identity": True,
                "sdk_put_get": True,
                "sdk_multipart": True,
                "teardown": True,
            },
            "runtime_receipt_sha256": sha256(
                qualification_dir / "runtime-receipt.json"
            ),
            "teardown_sha256": sha256(qualification_dir / "teardown.txt"),
        }
        (qualification_dir / "qualification.json").write_text(
            json.dumps(qualification, indent=2, sort_keys=True) + "\n"
        )
        return bundle, qualification_dir

    def run_verify(self, bundle: Path, qualification_dir: Path, **overrides):
        arguments = {
            "expected_source": SOURCE,
            "expected_version": VERSION,
            "expected_bundle_id": BUNDLE_ID,
            "expected_bundle_digest": BUNDLE_DIGEST,
            "expected_qualification_id": QUALIFICATION_ID,
            "expected_qualification_digest": QUALIFICATION_DIGEST,
        }
        arguments.update(overrides)
        return verify(bundle, qualification_dir, **arguments)

    def test_accepts_exact_retained_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, qualification_dir = self.fixture(Path(tmp))
            plan = self.run_verify(bundle, qualification_dir)
            self.assertTrue(plan["dry_run"])
            self.assertFalse(plan["publish"])
            self.assertEqual(plan["source_sha"], SOURCE)
            self.assertEqual(plan["oci_image_digest"], IMAGE_DIGEST)

    def test_accepts_unprefixed_upload_artifact_digest_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, qualification_dir = self.fixture(Path(tmp))
            qualification_path = qualification_dir / "qualification.json"
            qualification = json.loads(qualification_path.read_text())
            qualification["bundle_artifact_digest"] = BUNDLE_DIGEST.removeprefix(
                "sha256:"
            )
            qualification_path.write_text(json.dumps(qualification) + "\n")
            plan = self.run_verify(
                bundle,
                qualification_dir,
                expected_bundle_digest=BUNDLE_DIGEST.removeprefix("sha256:"),
                expected_qualification_digest=QUALIFICATION_DIGEST.removeprefix(
                    "sha256:"
                ),
            )
            self.assertEqual(plan["bundle_artifact"]["digest"], BUNDLE_DIGEST)
            self.assertEqual(
                plan["qualification_artifact"]["digest"], QUALIFICATION_DIGEST
            )

    def test_rejects_wrong_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, qualification_dir = self.fixture(Path(tmp))
            with self.assertRaisesRegex(ContractError, "provenance source"):
                self.run_verify(
                    bundle,
                    qualification_dir,
                    expected_source="f" * 40,
                )

    def test_rejects_wrong_retained_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, qualification_dir = self.fixture(Path(tmp))
            (bundle / "barmed-linux-x86_64").write_bytes(b"changed")
            with self.assertRaisesRegex(ContractError, "digest mismatch"):
                self.run_verify(bundle, qualification_dir)

    def test_rejects_incomplete_qualification(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, qualification_dir = self.fixture(Path(tmp))
            path = qualification_dir / "qualification.json"
            qualification = json.loads(path.read_text())
            qualification["checks"]["sdk_multipart"] = False
            path.write_text(json.dumps(qualification) + "\n")
            with self.assertRaisesRegex(ContractError, "not PASS"):
                self.run_verify(bundle, qualification_dir)


if __name__ == "__main__":
    unittest.main()
