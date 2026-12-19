#!/usr/bin/env python3
"""
Launch an Oracle Always Free Ampere (VM.Standard.A1.Flex) instance via OCI Python SDK.

Safety features:
- Checks for existing active A1.Flex instances first (prevents duplicates).
- Writes `instance_ready=true` to $GITHUB_OUTPUT on creation OR if already present,
  so the GitHub Actions workflow automatically disables itself.
- Handles HTTP 429 (TooManyRequests) and Out of Host Capacity safely (exit 0).
- Fails loudly on non-retryable errors (401/403/404/LimitExceeded/InvalidParameter).
- Never prints private key material.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timezone

import oci

ACTIVE_STATES = {"PROVISIONING", "RUNNING", "STARTING", "STOPPING", "STOPPED"}


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def log(level: str, msg: str) -> None:
    print(f"[{now_utc()}] [{level}] {msg}", flush=True)


def set_github_output(key: str, value: str) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def append_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")


def require_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        log("ERROR", f"Missing required environment variable: {name}")
        sys.exit(1)
    return val


def build_oci_config() -> tuple[dict, str | None]:
    """Build OCI SDK config dict from environment variables (or ~/.oci/config locally)."""
    key_content = os.environ.get("OCI_API_PRIVATE_KEY", "").strip()
    if key_content:
        tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".pem", delete=False, encoding="utf-8"
        )
        try:
            tmp.write(key_content + "\n")
        finally:
            tmp.close()
        os.chmod(tmp.name, 0o600)
        config = {
            "user": require_env("OCI_USER_OCID"),
            "fingerprint": require_env("OCI_FINGERPRINT"),
            "tenancy": require_env("OCI_TENANCY_OCID"),
            "region": require_env("OCI_REGION"),
            "key_file": tmp.name,
        }
        return config, tmp.name

    config_path = os.path.expanduser("~/.oci/config")
    if os.path.exists(config_path):
        return oci.config.from_file(config_path), None

    log("ERROR", "No OCI_API_PRIVATE_KEY env var and no ~/.oci/config found.")
    sys.exit(1)


def get_public_ip(
    compute: oci.core.ComputeClient,
    network: oci.core.VirtualNetworkClient,
    compartment_id: str,
    instance_id: str,
    wait_seconds: int = 0,
) -> str | None:
    if wait_seconds > 0:
        time.sleep(wait_seconds)
    try:
        vnic_attachments = compute.list_vnic_attachments(
            compartment_id=compartment_id, instance_id=instance_id
        ).data
        for va in vnic_attachments:
            if va.lifecycle_state in {"ATTACHED", "ATTACHING"} and va.vnic_id:
                vnic = network.get_vnic(va.vnic_id).data
                if vnic.public_ip:
                    return vnic.public_ip
    except Exception as exc:
        log("WARN", f"Could not fetch public IP yet: {exc}")
    return None


def find_existing_ampere(
    compute: oci.core.ComputeClient,
    compartment_id: str,
    display_name: str,
    requested_ocpus: float,
) -> oci.core.models.Instance | None:
    instances = compute.list_instances(compartment_id=compartment_id).data
    active_a1 = []
    for inst in instances:
        if inst.lifecycle_state not in ACTIVE_STATES:
            continue
        if inst.display_name == display_name:
            return inst
        if inst.shape == "VM.Standard.A1.Flex":
            active_a1.append(inst)

    total_ocpus = sum(
        (inst.shape_config.ocpus or 0) for inst in active_a1 if inst.shape_config
    )
    if total_ocpus >= requested_ocpus and active_a1:
        return active_a1[0]
    return None


def report_ready(
    reason: str,
    inst: oci.core.models.Instance,
    public_ip: str | None,
) -> None:
    log("SUCCESS", f"{reason}")
    log("SUCCESS", f"Instance ID: {inst.id} | Name: {inst.display_name} | State: {inst.lifecycle_state}")
    if public_ip:
        log("SUCCESS", f"Public IP: {public_ip}")
        ssh_cmd = f'ssh -i "$env:USERPROFILE\\.ssh\\oracle_ampere_key" ubuntu@{public_ip}'
        log("SUCCESS", f"SSH (PowerShell): {ssh_cmd}")
    else:
        ssh_cmd = 'ssh -i "$env:USERPROFILE\\.ssh\\oracle_ampere_key" ubuntu@<PUBLIC_IP>'
        log("INFO", "Public IP is still provisioning; check OCI Console in ~1 minute.")

    set_github_output("instance_ready", "true")
    set_github_output("instance_id", inst.id)
    if public_ip:
        set_github_output("public_ip", public_ip)

    append_summary(
        "\n".join(
            [
                "### Oracle Ampere Instance Ready (Auto-Stop Triggered)",
                f"- **Reason:** {reason}",
                f"- **Display Name:** `{inst.display_name}`",
                f"- **Instance OCID:** `{inst.id}`",
                f"- **Lifecycle State:** `{inst.lifecycle_state}`",
                f"- **Public IP:** `{public_ip or 'Still provisioning - check OCI Console'}`",
                f"- **SSH (Windows PowerShell):** `{ssh_cmd}`",
                "",
                "The GitHub Actions workflow is being **automatically disabled** so it stops retrying.",
            ]
        )
    )


def main() -> int:
    temp_key_path = None
    try:
        config, temp_key_path = build_oci_config()
        compartment_id = os.environ.get("OCI_COMPARTMENT_OCID", "").strip() or config["tenancy"]
        ad = require_env("OCI_AD")
        subnet_id = require_env("OCI_SUBNET_OCID")
        image_id = require_env("OCI_IMAGE_OCID")
        ssh_pubkey = require_env("OCI_SSH_PUBLIC_KEY")
        display_name = os.environ.get("OCI_DISPLAY_NAME", "ampere-free-4c-24g").strip()
        ocpus = float(os.environ.get("OCI_OCPUS", "4"))
        memory_gb = float(os.environ.get("OCI_MEMORY_GB", "24"))
        boot_gb = int(os.environ.get("OCI_BOOT_VOLUME_GB", "50"))
        max_attempts = max(1, int(os.environ.get("MAX_ATTEMPTS", "1")))
        retry_interval = max(15, int(os.environ.get("RETRY_INTERVAL_SECONDS", "60")))
        dry_check_only = os.environ.get("DRY_CHECK_ONLY", "").lower() in {"1", "true", "yes"}

        oci.config.validate_config(config)
        compute = oci.core.ComputeClient(config, retry_strategy=oci.retry.NoneRetryStrategy())
        network = oci.core.VirtualNetworkClient(config, retry_strategy=oci.retry.NoneRetryStrategy())

        if dry_check_only:
            existing = find_existing_ampere(compute, compartment_id, display_name, ocpus)
            if existing is not None:
                pub_ip = get_public_ip(compute, network, compartment_id, existing.id)
                report_ready("Ampere instance already exists in tenancy.", existing, pub_ip)
                return 0
            log("INFO", "DRY_CHECK_ONLY=true — no existing Ampere instance found; credentials valid.")
            set_github_output("instance_ready", "false")
            return 0

        details = oci.core.models.LaunchInstanceDetails(
            availability_domain=ad,
            compartment_id=compartment_id,
            display_name=display_name,
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                ocpus=ocpus,
                memory_in_gbs=memory_gb,
            ),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                image_id=image_id,
                boot_volume_size_in_gbs=boot_gb,
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(
                subnet_id=subnet_id,
                assign_public_ip=True,
            ),
            metadata={"ssh_authorized_keys": ssh_pubkey},
        )

        summary_lines = [
            f"### Retry Run Summary ({display_name})",
            f"- Planned attempts: `{max_attempts}` (interval `{retry_interval}s`)",
        ]

        for attempt in range(1, max_attempts + 1):
            # Layer 1: Pre-flight check before every attempt to prevent duplicates
            existing = find_existing_ampere(compute, compartment_id, display_name, ocpus)
            if existing is not None:
                pub_ip = get_public_ip(compute, network, compartment_id, existing.id)
                report_ready("Ampere instance already exists in tenancy.", existing, pub_ip)
                return 0

            log(
                "INFO",
                f"Attempt {attempt}/{max_attempts}: launching {display_name} ({int(ocpus)} OCPU, {int(memory_gb)} GB RAM, Boot {boot_gb}GB) in {ad}",
            )

            try:
                resp = compute.launch_instance(details)
                inst = resp.data
                pub_ip = get_public_ip(compute, network, compartment_id, inst.id, wait_seconds=20)
                report_ready(f"Instance launch request succeeded on attempt {attempt}/{max_attempts}!", inst, pub_ip)
                return 0

            except oci.exceptions.ServiceError as exc:
                status = exc.status
                code = str(exc.code or "")
                message = str(exc.message or "")
                combined = f"{code}: {message}"

                if status == 429 or "TooManyRequests" in code or "rate limit" in message.lower():
                    log("WARN", f"Attempt {attempt}/{max_attempts}: rate limited (HTTP {status} {combined}). Stopping this run safely until next schedule.")
                    summary_lines.append(f"- Attempt `{attempt}` `[{now_utc()}]`: Rate limited (`429 TooManyRequests`) — stopping run safely.")
                    break

                if "Out of host capacity" in message or "OutOfHostCapacity" in code:
                    log("INFO", f"Attempt {attempt}/{max_attempts}: Out of host capacity.")
                    summary_lines.append(f"- Attempt `{attempt}` `[{now_utc()}]`: Out of host capacity.")
                elif status in {500, 502, 503, 504} and "InternalError" in code:
                    log("WARN", f"Attempt {attempt}/{max_attempts}: Transient OCI error (HTTP {status} {combined}).")
                    summary_lines.append(f"- Attempt `{attempt}` `[{now_utc()}]`: Transient error (`{status} {code}`).")
                else:
                    # Non-retryable error (auth, quota limit, invalid parameter, missing resource)
                    set_github_output("instance_ready", "false")
                    log("ERROR", f"Non-retryable OCI error (HTTP {status} {combined}).")
                    append_summary(f"### Non-retryable OCI Error\n- HTTP `{status}` `{code}`: {message}")
                    return 1

            if attempt < max_attempts:
                sleep_for = retry_interval + (int(time.time()) % 7)
                log("INFO", f"Waiting {sleep_for}s before next attempt...")
                time.sleep(sleep_for)

        set_github_output("instance_ready", "false")
        append_summary("\n".join(summary_lines))
        return 0

    except Exception as exc:
        set_github_output("instance_ready", "false")
        log("ERROR", f"Unexpected error: {exc}")
        append_summary(f"### Unexpected Error\n```\n{exc}\n```")
        return 1

    finally:
        if temp_key_path and os.path.exists(temp_key_path):
            try:
                os.remove(temp_key_path)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
