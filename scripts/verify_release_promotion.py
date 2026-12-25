#!/usr/bin/env python3
"""Verify an exact retained Barme bundle and emit a non-publishing promotion plan."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


ASSETS = ("barmed-linux-x86_64", "barme-image-linux-amd64.oci.tar")
REQUIRED_CHECKS = (
    "checksum_replay",
    "binary_version",
    "oci_identity",
    "sdk_put_get",
    "sdk_multipart",
    "teardown",
)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SOURCE_RE = re.compile(r"^[0-9a-f]{40}$")


class ContractError(ValueError):
    """The retained artifact set does not satisfy the promotion contract."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ContractError(f"invalid JSON {path}: {error}") from error
    if not isinstance(value, dict):
        raise ContractError(f"expected JSON object in {path}")
    return value


def require_sha256(value: object, label: str, *, prefixed: bool = False) -> str:
    if not isinstance(value, str):
        raise ContractError(f"{label} must be a string")
    raw = value.removeprefix("sha256:") if prefixed else value
    if not SHA256_RE.fullmatch(raw):
        raise ContractError(f"{label} is not a SHA-256 digest")
    if prefixed and not value.startswith("sha256:"):
        raise ContractError(f"{label} must use the sha256: prefix")
    return value


def normalize_artifact_digest(value: object, label: str) -> str:
    """Normalize upload-artifact output and API digest forms to sha256:<hex>."""
    if not isinstance(value, str):
        raise ContractError(f"{label} must be a string")
    raw = value.removeprefix("sha256:")
    if not SHA256_RE.fullmatch(raw):
        raise ContractError(f"{label} is not a SHA-256 digest")
    return f"sha256:{raw}"


def parse_sums(path: Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    try:
        lines = path.read_text().splitlines()
    except OSError as error:
        raise ContractError(f"cannot read {path}: {error}") from error
    for line in lines:
        parts = line.split("  ", 1)
        if len(parts) != 2 or not SHA256_RE.fullmatch(parts[0]):
            raise ContractError(f"malformed SHA256SUMS line: {line!r}")
        name = parts[1]
        if Path(name).name != name or name in sums:
            raise ContractError(f"unsafe or duplicate SHA256SUMS name: {name!r}")
        sums[name] = parts[0]
    expected = {*ASSETS, "provenance.json"}
    if set(sums) != expected:
        raise ContractError(
            f"SHA256SUMS members differ: expected {sorted(expected)}, got {sorted(sums)}"
        )
    return sums


def verify(
    bundle: Path,
    qualification_dir: Path,
    *,
    expected_source: str,
    expected_version: str,
    expected_bundle_id: str,
    expected_bundle_digest: str,
    expected_qualification_id: str,
    expected_qualification_digest: str,
) -> dict[str, Any]:
    if not SOURCE_RE.fullmatch(expected_source):
        raise ContractError("expected source must be a full 40-character commit SHA")
    expected_bundle_digest = normalize_artifact_digest(
        expected_bundle_digest, "expected bundle digest"
    )
    expected_qualification_digest = normalize_artifact_digest(
        expected_qualification_digest,
        "expected qualification digest",
    )

    provenance = read_json(bundle / "provenance.json")
    qualification = read_json(qualification_dir / "qualification.json")
    sums = parse_sums(bundle / "SHA256SUMS")

    if provenance.get("source_sha") != expected_source:
        raise ContractError("provenance source does not match the expected source")
    if provenance.get("version") != expected_version:
        raise ContractError("provenance version does not match the expected version")
    source_tree = provenance.get("source_tree_sha")
    if not isinstance(source_tree, str) or not SOURCE_RE.fullmatch(source_tree):
        raise ContractError("provenance source tree is not a full Git SHA")
    image_digest = require_sha256(
        provenance.get("image_digest"), "provenance image digest", prefixed=True
    )
    expected_image_tag = f"barme:qualification-{expected_version}-{expected_source[:12]}"
    if provenance.get("image_tag") != expected_image_tag:
        raise ContractError("provenance image tag is not the expected local-only tag")

    observed_files: dict[str, str] = {}
    for name, expected_digest in sums.items():
        path = bundle / name
        if not path.is_file():
            raise ContractError(f"missing retained bundle member: {name}")
        actual = sha256(path)
        if actual != expected_digest:
            raise ContractError(f"retained bundle digest mismatch: {name}")
        observed_files[name] = actual

    if qualification.get("result") != "PASS":
        raise ContractError("qualification result is not PASS")
    for field, expected in (
        ("source_sha", expected_source),
        ("source_tree_sha", source_tree),
        ("version", expected_version),
        ("bundle_artifact_id", expected_bundle_id),
        ("image_digest", image_digest),
    ):
        if str(qualification.get(field)) != expected:
            raise ContractError(f"qualification {field} does not match")
    if normalize_artifact_digest(
        qualification.get("bundle_artifact_digest"),
        "qualification bundle artifact digest",
    ) != expected_bundle_digest:
        raise ContractError("qualification bundle_artifact_digest does not match")
    if qualification.get("file_sha256") != observed_files:
        raise ContractError("qualification file digests do not match retained bytes")

    checks = qualification.get("checks")
    if not isinstance(checks, dict) or set(checks) != set(REQUIRED_CHECKS):
        raise ContractError("qualification check set is incomplete or unexpected")
    failed = [name for name in REQUIRED_CHECKS if checks.get(name) is not True]
    if failed:
        raise ContractError(f"qualification checks are not PASS: {failed}")

    runtime_receipt = qualification_dir / "runtime-receipt.json"
    teardown_receipt = qualification_dir / "teardown.txt"
    if sha256(runtime_receipt) != qualification.get("runtime_receipt_sha256"):
        raise ContractError("runtime receipt digest does not match qualification")
    if sha256(teardown_receipt) != qualification.get("teardown_sha256"):
        raise ContractError("teardown receipt digest does not match qualification")

    return {
        "dry_run": True,
        "publish": False,
        "source_sha": expected_source,
        "source_tree_sha": source_tree,
        "version": expected_version,
        "release_tag": f"v{expected_version}",
        "bundle_artifact": {
            "id": expected_bundle_id,
            "digest": expected_bundle_digest,
        },
        "qualification_artifact": {
            "id": expected_qualification_id,
            "digest": expected_qualification_digest,
        },
        "release_assets": {
            name: observed_files[name] for name in ASSETS
        },
        "oci_image_digest": image_digest,
        "planned_docker_tags": [expected_version, "latest"],
        "required_action": (
            "publish these exact retained bytes and retag this exact OCI digest; "
            "do not rebuild"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--qualification-dir", type=Path, required=True)
    parser.add_argument("--expected-source", required=True)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--expected-bundle-id", required=True)
    parser.add_argument("--expected-bundle-digest", required=True)
    parser.add_argument("--expected-qualification-id", required=True)
    parser.add_argument("--expected-qualification-digest", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = verify(
            args.bundle,
            args.qualification_dir,
            expected_source=args.expected_source,
            expected_version=args.expected_version,
            expected_bundle_id=args.expected_bundle_id,
            expected_bundle_digest=args.expected_bundle_digest,
            expected_qualification_id=args.expected_qualification_id,
            expected_qualification_digest=args.expected_qualification_digest,
        )
    except ContractError as error:
        parser.exit(1, f"PROMOTION_DRY_RUN=REJECT reason={error}\n")
    args.output.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    print(
        "PROMOTION_DRY_RUN=PASS",
        f"source={plan['source_sha']}",
        f"version={plan['version']}",
        f"image_digest={plan['oci_image_digest']}",
        "publish=false",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

