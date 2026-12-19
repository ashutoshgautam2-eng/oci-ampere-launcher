# Oracle Always Free Ampere Auto-Launch (GitHub Actions)

Runs automatically via GitHub Actions on off-peak minutes (`3,13,23,33,43,53 * * * *`, 5 attempts × 60s per run) to launch an Oracle Always Free Ampere instance (`VM.Standard.A1.Flex`, 4 OCPU, 24 GB RAM) and **automatically disables the workflow as soon as the instance is created** (or if an active one already exists).

## Safety
- **No secrets or OCIDs are stored in this repository.** Everything is injected from GitHub Encrypted Secrets.
- `.gitignore` excludes `*.pem`, `*.key`, `*.pub`, `*_key`, `.oci/`, `.venv/`, and logs.
- Pre-flight check detects any existing active `ampere-free-4c-24g` (or >= 4 OCPU `VM.Standard.A1.Flex`) instance and disables the workflow instead of creating duplicates.
- HTTP `429 TooManyRequests` and `Out of host capacity` exit cleanly (`0`) so the next scheduled run retries safely.
- Auth/quota/parameter errors fail loudly (`1`).

## Required GitHub Repository Secrets
| Secret Name | Value |
|---|---|
| `OCI_USER_OCID` | OCI User OCID |
| `OCI_TENANCY_OCID` | OCI Tenancy OCID |
| `OCI_FINGERPRINT` | API Key Fingerprint |
| `OCI_REGION` | Region (e.g. `ap-mumbai-1`) |
| `OCI_API_PRIVATE_KEY` | Full contents of your `.pem` API private key |
| `OCI_AD` | Availability Domain |
| `OCI_SUBNET_OCID` | Public Subnet OCID |
| `OCI_IMAGE_OCID` | Ubuntu ARM (`aarch64`) Image OCID |
| `OCI_SSH_PUBLIC_KEY` | Contents of your new SSH `.pub` key |

## Connecting Once Created
Check the **Actions** tab summary for the Public IP, then connect from Windows PowerShell:
```powershell
ssh -i "$env:USERPROFILE\.ssh\oracle_ampere_key" ubuntu@<PUBLIC_IP>
```
