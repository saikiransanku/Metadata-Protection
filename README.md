# Metadata Protection and Governance

A Django web application for managing citizen service applications and sensitive metadata through a role-based governance workflow. It includes application review, policy thresholds, audit records, encrypted file handling, reports, and security benchmarking.

## Features

- **Public / Edge layer:** citizens can create accounts, submit service applications, and manage department-specific dossier information.
- **District Officer / Fog layer:** authorized officers review applications and citizen submissions, approve or reject requests, and generate reports.
- **State Officer / Cloud layer:** authorized officers manage users, configure decision margins, review final decisions, and export application data.
- **Application reports:** downloadable citizen, department, and application PDF reports.
- **Metadata protection:** encrypted records and files, key-version support, and authentication checks.
- **Audit and benchmarking:** transaction history, local content-addressed file storage, blockchain proof recording, and protocol benchmark views.

Account registration and officer permissions are approval-based. The first state officer account is handled specially by the application; subsequent accounts follow the configured approval workflow.

## Requirements

- Python 3
- pip

The Python dependencies are listed in [`requirements.txt`](requirements.txt).

## Local setup

From the repository root, create and activate a virtual environment, then install the dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS or Linux, activate the environment with:

```sh
source .venv/bin/activate
```

Create the Django database tables and start the development server:

```sh
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in a browser. The Django admin is available at `/django-admin/`.

## Configuration

The application reads configuration from environment variables:

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | Set to `production` to disable Django debug mode. |
| `DATA_ENCRYPTION_KEY` | Active key used to encrypt records and files. |
| `DATA_ENCRYPTION_KEY_VERSION` | Version number for the active encryption key; defaults to `1`. |
| `DATA_ENCRYPTION_KEY_V<number>` | Retained key for decrypting records encrypted with a previous key version. |
| `OPENROUTER_API_KEY` | API key used by the XAI integration. |
| `ENABLE_ONCHAIN_WRITES` | Set to `true` to enable optional on-chain writes when the blockchain settings below are also provided. |
| `WEB3_PROVIDER_URI` | Web3-compatible blockchain RPC endpoint. |
| `BLOCKCHAIN_PRIVATE_KEY` | Signing key for optional on-chain writes. |
| `GOVERNANCE_CONTRACT_ADDRESS` | Contract address; the application has a default address if omitted. |

Set these variables in your shell or deployment environment. For local development, the project reads them from the root `.env` file; that file is ignored by Git. The local file should define `SESSION_SECRET`, `DATA_ENCRYPTION_KEY`, `DATA_ENCRYPTION_KEY_VERSION`, `OPENROUTER_API_KEY`, `PINATA_API_KEY`, and `PINATA_API_SECRET` as needed. Never commit credentials. Keep old encryption keys available as `DATA_ENCRYPTION_KEY_V<number>` until all records using those versions have been migrated. Review Django's production deployment checklist and the cryptographic implementation before handling real personal or sensitive data.

The Django account database uses SQLite at `auth.sqlite3` and has no separate database username or password in the code. Account passwords are stored by Django as password hashes.

## Local data

- `auth.sqlite3` stores Django accounts and application models.
- `var/governance.json` stores governance records, audit transactions, and benchmark data.
- `var/pinata_ipfs/` stores locally pinned content-addressed files.

These are local runtime data and are excluded from Git. Back them up separately if you need to preserve local accounts or records.

The optional blockchain writer requires a Web3-compatible Python package and a configured RPC endpoint and signer. Without an enabled external writer, the app records a local simulated transaction. Content-addressed files are stored locally; the local storage implementation does not itself upload data to a public IPFS network.

## Tests

Run the Django test suite with:

```sh
python manage.py test
```

## Project layout

```text
contracts/          Solidity audit contract and JavaScript helper
governance/         Django app, workflows, services, templates, and tests
governance_project/ Django project configuration and URL routing
manage.py           Django management entry point
requirements.txt    Python dependencies
```
