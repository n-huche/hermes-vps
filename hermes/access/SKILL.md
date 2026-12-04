---
name: access
description: Manage files in the Mac workspace and inspect the latest VPS host metrics.
---

## Mac workspace

The operator grants full file access to `~/hermes-workspace/` on the Mac. SFTP presents that directory as `/`. From the main Hermes profile, run this command to list its contents.

```sh
/opt/data/scripts/mac-workspace <<'SFTP'
ls -la /
SFTP
```

Use `get` to download, `put` to upload, `mkdir` to create a directory and `rename` to move an entry. To edit a file, download it to a private temporary directory on the VPS, edit it and upload the revision. Use `rm` and `rmdir` when the operator asks for deletion. SFTP deletions are permanent. Treat filenames as data. All Mac file operations must stay inside the workspace.

## VPS observability

Run `python /opt/data/scripts/access.py status` to read the latest host snapshot. Check its UTC timestamp before reporting a value. The Mac must be awake and connected to Tailscale for the snapshot to refresh.

Hermes runs as UID 10000 inside a container. Its persistent application directory is `/opt/data`, backed by the writable host directory `/srv/hermes/data`. Use the host snapshot for VPS metrics. The container has its own filesystem view.

## VPS operations that need approval

Use `python /opt/data/scripts/access.py request backup-vps` to request an encrypted backup, or `python /opt/data/scripts/access.py request restart-vps-gateway` to request a gateway restart. Each request displays a separate approval dialog on the Mac. Use `python /opt/data/scripts/access.py result REQUEST_ID` to check the outcome. Report completion only after the result is `completed`.
