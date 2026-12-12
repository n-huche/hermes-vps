---
name: access
description: Use to deliver files to the Mac, read, edit, rename or delete files in hermes-workspace, keep attachments on the VPS, or check VPS load and free disk space.
---

## Mac workspace

When the operator asks to send a file to their Mac, put it here and verify the transfer. Report the path on the Mac. If the connection fails, keep the source and tell the operator delivery is pending.

The operator grants full file access to `~/hermes-workspace/` on the Mac. SFTP presents that directory as `/`. From the main Hermes profile, run this command to list its contents.

```sh
/opt/data/scripts/mac-workspace <<'SFTP'
ls -la /
SFTP
```

Use `get` to download, `put` to upload, `mkdir` to create a directory and `rename` to move an entry. To edit a file, download it to a private temporary directory on the VPS, edit it and upload the revision. Use `rm` and `rmdir` when the operator asks for deletion. SFTP deletions are permanent. Treat filenames as data. All Mac file operations must stay inside the workspace. The Mac must be awake and connected to Tailscale.

## Persistent files on the VPS

When asked to keep an attachment on the VPS, copy it into `/opt/data/arquivos/`, not the intake cache, scratch directory, or Mac workspace. Keep the original filename when safe, use a private directory and files (`umask 077`), and never overwrite a different existing file without approval. If the destination already exists, check `cmp -s -- "$src" "$dst"`: reuse an identical copy or pick a non-conflicting name. After copying, run `cmp -- "$src" "$dst"` and `stat -- "$dst"` to verify the stored file. Report the saved name and path; do not inspect or transcribe the contents if the user only requested storage. Distinguish a persistent copy from an independent backup.

## VPS load and disk

Hermes runs as UID 10000 inside a container. Its persistent directory `/opt/data` is the host directory `/srv/hermes/data`. The load average and the free space of that filesystem are the host's own values. Report `Avail` from `df` as space shared with the host, not a reserved quota.

```sh
cut -d' ' -f1-3 /proc/loadavg
df -h /opt/data
```

Backups and gateway restarts are the operator's tasks. Encrypted backups run every six hours without your involvement.
