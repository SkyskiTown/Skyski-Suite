# Skyski Shared Email v0.9.7

v0.9.4: Personal/shared mail templates and HTML stationery, with embedded images and fallback text. Recipient and subject fields in the editor expand and shrink as text wraps; wrapping never adds line breaks to the sent headers. Existing review and autosave rules remain in force.

Version 0.9.7 passed automated regression; production security audit and live mailbox integration remain pending.

## Next steps

Validate live Gmail, Outlook and AI integration, long-running operation, production security, pagination and background Web Push. Consult the original Chinese README for the version-specific limitations and deployment steps.

## Version history

- v0.1.0: Dual mailbox and multi-user collaboration; Windows deployment.
- v0.2.0: Draft review and AI-assisted email processing.
- v0.3.0: Custom rules and draft autosave.
- v0.4.0: Outgoing attachments.
- v0.5.0: Outlook large attachments and online previews.
- v0.6.0: Office layout previews, forwarding attachments and upload resumption.
- v0.7.0: Preview cache, upload progress and resumable browser uploads.
- v0.8.0: Upload speed and estimated remaining time.
- v0.9.0: Skyski user interface.
- v0.9.1: Simplified navigation and inbox filters.
- v0.9.2: Remove email deletion; retain archiving.
- v0.9.3: Approved brighter hierarchical interface theme.
- v0.9.4: Personal/shared templates, HTML stationery and auto-growing header fields.
- v0.9.5: Recipient chips, dark/system/scheduled appearance, custom palettes and Windows initialization fixes.
- v0.9.6: Auto-growing/shrinking message and template bodies; corrected dark/custom button states.
- v0.9.7: Account suspension/reactivation, administrator password reset with mandatory password change, TOTP and recovery codes, native browser new-mail notifications, and protected draft navigation.

## Prerequisites

Windows: 64-bit Windows Server 2022 (tested) or Windows 10/11 (not separately tested) and 64-bit Python 3.12 (recommended) or 3.13 with pip and venv. Linux: maintained Docker Engine and Compose v2; the image supplies Python 3.12 and LibreOffice components. Suggested starting resources (not measured minimums): 2 CPU cores, 4 GB RAM and 10 GB free space; 8 GB RAM for multiple users or Office previews. Use a supported browser; port 8080 is bound to loopback by default. Install/build requires access to package/image repositories. Mail requires separately authorized Gmail API or Microsoft Graph OAuth applications and network access; AI is optional and off by default. Office layout preview is optional and off by default; Windows requires LibreOffice if enabled. Remote access should use HTTPS with a valid certificate and matching OAuth callback URLs. Runtime dependency ranges are in requirements.txt; development-only dependencies are in requirements-test.txt. No external SQL server or Node.js is required at runtime. See [full prerequisites and checks (Chinese)](README-Requirements.md). Windows Server 2022 native launcher (Python 3.12/3.13), Docker build and deployment, and real Chromium scenarios passed. Live mail and AI integrations remain unverified.

## Deployment

Windows: follow README-Windows.md. Docker: follow README-Docker.md and the included compose.yaml. Keep the data directory and .env configuration when upgrading. Never commit real mailbox credentials, tokens or database files.

This English overview summarizes the current release. The Chinese guides provide detailed deployment and feature instructions.

## Account administration and security

Administrators can suspend/reactivate other accounts or reset their passwords. Existing sessions are revoked; users must change temporary passwords before accessing mail. Password resets do not disable TOTP. Every account can enable authenticator-based TOTP (six digits, 30 seconds), save eight single-use recovery codes, regenerate recovery codes, and disable TOTP with password and a valid second factor. Manual secret entry is supported; online administrative removal of TOTP is not provided.

## Browser notifications

Open System Settings and select Enable browser notifications, then allow the browser’s native site permission prompt. Newly received deduplicated email triggers a native notification, with no separate in-page notification center. The notification contains no subject, sender or body; clicking opens the corresponding email. HTTPS or localhost and an open authenticated page are required; background Web Push after closing all pages is not implemented. Delivery also depends on the mail synchronization interval and operating system settings.

## Upgrade and verification

Stop the service and back up the data directory or original Docker volume, token.key and .env. New account fields and notification tables are created automatically; existing users do not need to be recreated. Do not downgrade against a migrated database; restore the pre-upgrade backup instead. No new production dependencies or provider authorization scopes are required.

64 Python tests, 11 JavaScript tests, eight real Chromium scenarios and four cross-platform jobs passed. Windows Server 2022 (Python 3.12 and 3.13) passed 25 source and three extracted-package tests per version. Docker build and container replacement were exercised. Live mail/AI, actual desktop notification display on Windows, manual CMD double-clicks and independent production security audit remain unverified. See TEST-REPORT.txt and [account security guide (Chinese)](README-Security.md).

## Actual browser screenshots

Screenshots were captured from the running application using synthetic test data. All screenshots were captured from v0.9.7 using the actual backend; these are not screenshots of a native Windows or Docker installation. No real email was sent.

**Unified inbox**

![Unified inbox](docs/screenshots/inbox.png)

**HTML stationery designer**

![HTML stationery designer](docs/screenshots/stationery-02-stationery-designer.png)

**Auto-growing recipient and subject fields**

![Auto-growing recipient and subject fields](docs/screenshots/header-expanded.png)

Version 0.9.5 adds recipient address chips and per-browser appearance controls. See README-Appearance.md.

**Recipient chips**

![Recipient chips](docs/screenshots/recipient-chips.png)

**Dark appearance settings**

![Dark appearance settings](docs/screenshots/appearance-dark-settings.png)

**Dark compose view**

![Dark compose view](docs/screenshots/dark-compose.png)

**Custom appearance**

![Custom appearance](docs/screenshots/appearance-custom.png)

**Mobile compose**

![Mobile compose](docs/screenshots/mobile-compose.png)

Message and template body fields automatically grow and shrink, preserve explicit newlines and scroll with the editor rather than inside the field. The existing save and review workflow is unchanged.

**Expanded message body**

![Expanded message body](docs/screenshots/header-body-expanded.png)

**Collapsed message body**

![Collapsed message body](docs/screenshots/header-body-collapsed.png)

**User management**

![User management](docs/screenshots/user-management.png)

**Account security**

![Account security](docs/screenshots/account-security.png)

**Browser notification settings**

![Browser notification settings](docs/screenshots/browser-notifications.png)


Development branch: optional standards-based Web Push and installable PWA (browser-native installation only; no custom install buttons or prompt interception), with SSE fallback, no offline mail cache, encrypted subscriptions, bounded retries and revocation. See README-PWA.md / README-PWA.txt. Actual browser-vendor delivery remains unverified.

## Skyski Console MFA delegation

Default `INBOX_MFA_MODE=local` preserves existing email TOTP. After configuring the protected Console reverse proxy, set `PUBLIC_URL=https://email.suite.example`, `INBOX_MFA_MODE=console`, and a separate `SKYSKI_EMAIL_GATEWAY_KEY` (32+ URL-safe characters) in the email `.env`; use the identical key when rendering Console Nginx. Restart email and safely reload Nginx. Every HTTP request requires the gateway proof; email usernames, passwords and roles remain mandatory. Local TOTP APIs and controls are disabled in this mode. Existing secrets and recovery codes are retained for rollback to local mode. Keep upstream ports private and use loopback or an isolated trusted network. Verify real OAuth, Web Push, SSE and uploads before production use.

Development SSO mode: set INBOX_MFA_MODE=sso, HTTPS email PUBLIC_URL, the separate gateway key, and SKYSKI_SSO_BINDINGS (JSON mapping immutable 43-character Console subjects to existing numeric mail user IDs). Explicit one-to-one binding is mandatory; never match usernames. Local password/TOTP and account mutation endpoints are blocked, business roles and data retained. Every request requires gateway proof and subject; local sessions are bound to the subject. Return to Console for global sign-out. Automatic account provisioning and live OAuth/push/stream integration remain unverified or pending. Local mode rollback rejects SSO-created sessions.

Joint SSO test: tests/console_email_live.py runs both real apps, Nginx HTTPS and Chromium against a pinned, hash-verified Console snapshot (58768a185f53a7e310e8c1f88298038b720d1e09). It is test-only and excluded from deployment packages; update the snapshot when the Console changes. No production credentials, mail or external push transport are used.

Development security policy: only skyskitown@gmail.com and skyskitown@outlook.com may be authorized, including initial authorization and reauthorization. A unique owner is enforced in the database; supervisors and agents cannot authorize providers or add another owner. OAuth state is bound to its initiating session. Credentials remain encrypted on the server, never in API responses. Upgrade fails closed on unexpected stored mailboxes or multiple owners; back up and migrate manually without data deletion. Bind the unique Console owner explicitly to the unique mail owner ID. Do not grant collaborators server or provider account access. No web unlink route; the owner can revoke access at the provider. Live provider authorization and actual mail delivery remain untested.

IM development checkpoint (2026-12-17): durable local account deactivation/revocation synchronization added; pending CI. Requires MSN Bridge develop 77c0f26+. See README-IM.md for outage and SSO limitations.
