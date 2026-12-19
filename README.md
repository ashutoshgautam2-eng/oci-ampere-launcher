# Oracle Always Free Ampere Auto-Launch (GitHub Actions)

Runs via GitHub Actions `workflow_dispatch` (triggered reliably every 5 minutes by an external cron like [cron-job.org](https://cron-job.org)) to launch an Oracle Always Free Ampere instance (`VM.Standard.A1.Flex`, 4 OCPU, 24 GB RAM) and **automatically disables the workflow as soon as the instance is created** (or if an active one already exists).

## External Cron Setup (cron-job.org)
1. Create a fine-grained GitHub PAT scoped only to this repo with **Actions: Read and write**.
2. In **cron-job.org**, create a job running **every 5 minutes**:
   - **URL:** `https://api.github.com/repos/ashutoshgautam2-eng/oci-ampere-launcher/actions/workflows/launch-ampere.yml/dispatches`
   - **Method:** `POST`
   - **Headers:**
     - `Accept: application/vnd.github+json`
     - `Authorization: Bearer <YOUR_FINE_GRAINED_PAT>`
     - `X-GitHub-Api-Version: 2022-11-28`
     - `Content-Type: application/json`
     - `User-Agent: cron-job-org`
   - **Body:** `{"ref":"main"}`
3. Expect HTTP `204 No Content`. Once the instance is created, the workflow disables itself and subsequent triggers return `422` (which also alerts you via cron-job.org!).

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
