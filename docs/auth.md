# Account sessions

## Online boundary

Within auth, only `auth login` contacts Beli. See also [live ingest](snapshots.md).
Login supports email and password, not Apple
or Google sign-in. It sends one login request and, on success, reads the
signed-in user. There is no restaurant fetch, automatic retry, host discovery,
or automatic fallback to credentials in the environment. An HTTP failure
stops the exchange. The contract is tested with synthetic responses; live
compatibility is not established.

For unattended login use `auth login --account LABEL --email EMAIL
--password-stdin --non-interactive --format json` with one password line
piped from a trusted secret provider. Do not put a password on the command
line. JSON, non-TTY, `--non-interactive`, and `--no-input` modes never prompt.
Interactive login asks for missing values. For scripts and status, omission
of the label requires exactly one configured account.

## Local state

The root follows the [README](../README.md#check-local-paths). Account labels
use 1–64 ASCII letters, digits, underscores or hyphens, starting with a letter
or digit. Case must match. Labels differing only by case are rejected.

- `config.json` maps each label to an `accounts.<label>.user_id`. The login
  response's access and refresh identities must match the signed-in user.
  This first verified ID pins the label. Another ID cannot replace it, and
  the same ID cannot be claimed by a second label. Do not infer ownership of
  an existing nonempty account directory.
- `accounts/<label>/session.json` holds the access and refresh tokens as
  **plaintext** in an owner-only file. Protect the entire directory and its
  backups. Neither the password nor the login email is saved.
- Writers serialize changes under `.auth.lock`. Replace each file atomically,
  binding the user before saving tokens. If the first session write fails,
  the label may be bound with no session. Sign in again as the same user.
- `auth clear --account LABEL --force` removes that session only. It does not
  revoke remote access, remove the binding, or erase cached data.

## Local status

`auth status --account LABEL --format json` returns `account`, `configured`,
and `state`. Exit 0 means the check ran, not that a session is valid.

- `unexpired`: access token outside the client's expiry margin.
- `refreshable`: access token expired or near expiry, refresh token not expired.
- `expired`: no usable expiry remains. Log in again if needed.
- `missing`: no session file. No directories are created by this check.
- `unsafe`, `invalid`, `mismatch`: check permissions, file shape, or binding
  before proceeding. Do not copy tokens between labels.

Local status reads token claims without verifying signatures or contacting
Beli. Never use it as proof of remote identity. Errors go to stderr, not JSON
stdout. Never expose response bodies, passwords or tokens in diagnostics.
