"""Create and verify bounded, signed, encrypted audit archive objects."""

import argparse
import base64
import hashlib
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any

import rfc8785
from agentops_domain.wire import strict_json
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import Engine, text

from database.connection import postgres_engine

MAX_PAYLOAD = 24 * 1024 * 1024
ZERO_HASH = "0" * 64
PSS = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32)
Signer = Callable[[bytes], bytes]


def snapshot(engine: Engine, after: int, anchor: str) -> bytes:
    if (
        engine.url.username != "agentops_archive"
        or after < 0
        or not re.fullmatch(r"[0-9a-f]{64}", anchor)
    ):
        raise ValueError(
            "Use a dedicated archive login and a verified prior chain anchor."
        )
    with engine.connect() as connection:
        connection = connection.execution_options(isolation_level="REPEATABLE READ")
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            if (
                connection.exec_driver_sql(
                    "SELECT agentops.verify_audit()"
                ).scalar_one()
                is not True
            ):
                raise ValueError("The audit chain did not verify.")
            digest, chunks = anchor, bytearray()
            for event in connection.execute(
                text("SELECT event FROM agentops.audit_archive_chunk(:after)"),
                {"after": after},
            ).scalars():
                if event["previous_hash"] != "\\x" + digest:
                    raise ValueError(
                        "The audit snapshot does not extend the approved anchor."
                    )
                digest = event["event_hash"][2:]
                chunks.extend(rfc8785.dumps(event) + b"\n")
                if len(chunks) > MAX_PAYLOAD:
                    raise ValueError("Audit archive byte limit reached.")
    return bytes(chunks)


def body_summary(events: bytes) -> dict[str, Any]:
    if not events or len(events) > MAX_PAYLOAD or not events.endswith(b"\n"):
        raise ValueError("Audit object is empty or outside archive limits.")
    rows = [strict_json(line) for line in events.splitlines()]
    if not rows or len(rows) > 2048:
        raise ValueError("Audit archive exceeded its row limit.")
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid audit record.")
    first, last = rows[0], rows[-1]
    if not isinstance(first, dict) or not isinstance(last, dict):
        raise ValueError("Invalid audit boundaries.")
    last_number = first.get("sequence")
    previous = first.get("previous_hash")
    if not isinstance(last_number, int) or not isinstance(previous, str):
        raise ValueError("Invalid audit sequence or anchor.")
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.get("sequence") != last_number
            or row.get("previous_hash") != previous
            or not isinstance(row.get("event_hash"), str)
            or not re.fullmatch(r"\\x[0-9a-f]{64}", row["event_hash"])
        ):
            raise ValueError("Audit object has a gap or invalid linkage.")
        previous = row["event_hash"]
        last_number += 1
    return {
        "first_sequence": first["sequence"],
        "last_sequence": last["sequence"],
        "previous_hash": first["previous_hash"][2:],
        "last_hash": last["event_hash"][2:],
        "sha256": hashlib.sha256(events).hexdigest(),
    }


def seal(events: bytes, signer: Signer) -> bytes:
    manifest = {
        **body_summary(events),
        "version": 1,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    envelope = rfc8785.dumps(
        {
            "manifest": manifest,
            "signature": base64.b64encode(signer(rfc8785.dumps(manifest))).decode(),
        }
    )
    return envelope + b"\n" + events


def verify(archive: bytes, key: rsa.RSAPublicKey) -> dict[str, Any]:
    header, delimiter, events = archive.partition(b"\n")
    if not delimiter or len(header) > 4096:
        raise ValueError("Invalid archive envelope.")
    envelope = strict_json(header)
    if not isinstance(envelope, dict) or set(envelope) != {"manifest", "signature"}:
        raise ValueError("Invalid archive envelope.")
    manifest = envelope["manifest"]
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("Invalid archive version.")
    key.verify(
        base64.b64decode(envelope["signature"], validate=True),
        rfc8785.dumps(manifest),
        PSS,
        hashes.SHA256(),
    )
    for name, value in body_summary(events).items():
        if manifest.get(name) != value:
            raise ValueError("Audit archive contents do not match the signature.")
    return manifest


def public_key(path: Path) -> rsa.RSAPublicKey:
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
        raise ValueError("Audit signing requires a trusted RSA public key.")
    return key


def latest(
    s3: Any, account: str, bucket: str, key: rsa.RSAPublicKey
) -> dict[str, Any] | None:
    newest: str | None = None
    pages = s3.get_paginator("list_objects_v2").paginate(
        Bucket=bucket,
        ExpectedBucketOwner=account,
        Prefix="checkpoints/",
    )
    for index, page in enumerate(pages):
        if index >= 10:
            raise ValueError("Audit checkpoint listing exceeded its limit.")
        for item in page.get("Contents", []):
            name = item["Key"]
            if re.fullmatch(r"checkpoints/[0-9]{20}\.ndjson", name) and (
                newest is None or name > newest
            ):
                newest = name
    if newest is None:
        return None
    reply = s3.get_object(Bucket=bucket, ExpectedBucketOwner=account, Key=newest)
    with reply["Body"] as body:
        archive = body.read(MAX_PAYLOAD + 4097)
    manifest = verify(archive, key)
    if newest != f"checkpoints/{manifest['first_sequence']:020d}.ndjson":
        raise ValueError("Checkpoint object is outside its verified sequence.")
    return manifest


def publish(previous: Path | None) -> None:
    region = os.environ["AWS_REGION"]
    account = os.environ["AGENTOPS_AUDIT_ACCOUNT"]
    bucket = os.environ["AGENTOPS_AUDIT_BUCKET"]
    signing = os.environ["AGENTOPS_AUDIT_SIGNING_KEY"]
    encryption = os.environ["AGENTOPS_AUDIT_ENCRYPTION_KEY"]
    pattern = rf"arn:aws:kms:{re.escape(region)}:{re.escape(account)}:key/[a-f0-9-]+"
    if (
        not re.fullmatch(r"[0-9]{12}", account)
        or not re.fullmatch(r"[a-z]{2}-[a-z]+-[0-9]+", region)
        or not re.fullmatch(r"[a-z][a-z0-9-]{5,49}[a-z0-9]", bucket)
        or not re.fullmatch(pattern, signing)
        or not re.fullmatch(pattern, encryption)
        or signing == encryption
    ):
        raise ValueError("Use the exact audit bucket, signing and storage keys.")
    key_data = os.environ.get("AGENTOPS_AUDIT_PUBLIC_KEY_PEM")
    if key_data is None:
        key = public_key(Path(os.environ["AGENTOPS_AUDIT_PUBLIC_KEY_FILE"]))
    else:
        candidate = serialization.load_pem_public_key(key_data.encode("ascii"))
        if not isinstance(candidate, rsa.RSAPublicKey) or candidate.key_size < 2048:
            raise ValueError("Audit signing requires a trusted RSA public key.")
        key = candidate

    session = import_module("boto3").Session(region_name=region)
    credentials = session.get_credentials()
    if credentials is None or credentials.method != "container-role":
        raise ValueError("Publishing requires the dedicated audit task identity.")
    kms = session.client("kms")
    s3 = session.client("s3")
    try:
        prior = (
            verify(previous.read_bytes(), key)
            if previous
            else latest(s3, account, bucket, key)
        )
        engine = postgres_engine(os.environ["AGENTOPS_ARCHIVE_DSN"])
        try:
            after, anchor = (
                (prior["last_sequence"], prior["last_hash"])
                if prior
                else (0, ZERO_HASH)
            )
            events = snapshot(engine, after, anchor)
        finally:
            engine.dispose()
        if not events:
            return
        algorithm = "RSASSA_PSS_SHA_256"

        def sign(manifest: bytes) -> bytes:
            reply = kms.sign(
                KeyId=signing,
                Message=manifest,
                MessageType="RAW",
                SigningAlgorithm=algorithm,
            )
            return bytes(reply["Signature"])

        artifact = seal(events, sign)
        manifest = verify(artifact, key)
        object_key = f"checkpoints/{manifest['first_sequence']:020d}.ndjson"
        s3.put_object(
            Bucket=bucket,
            ExpectedBucketOwner=account,
            Key=object_key,
            Body=artifact,
            ContentType="application/x-ndjson",
            ServerSideEncryption="aws:kms",
            SSEKMSKeyId=encryption,
            IfNoneMatch="*",
            ChecksumSHA256=base64.b64encode(hashlib.sha256(artifact).digest()).decode(),
        )
    finally:
        kms.close()
        s3.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="mode", required=True)
    check = commands.add_parser("verify")
    check.add_argument("archive", type=Path)
    check.add_argument("key", type=Path)
    sync = commands.add_parser("publish")
    sync.add_argument("--previous", type=Path)
    args = parser.parse_args()
    if args.mode == "verify":
        item = verify(args.archive.read_bytes(), public_key(args.key))
        print(
            f"Verified audit sequences {item['first_sequence']} through {item['last_sequence']}."
        )
    else:
        publish(args.previous)


if __name__ == "__main__":
    main()
