# rsync: copy run results from the Fedora laptop to the Mac

Run on the **Mac** (not inside the SSH session), from any folder: both paths are absolute.
`<user>` and `<fedora-ip>`: see `tailscale-setup.md`.

## Copy testbed results
```bash
rsync -av --include="tb_*/***" --include="*.log" --exclude="*" \
  "<user>@<fedora-ip>:~/Bachelorarbeit/experiment/data/" ~/Bachelorarbeit/experiment/data/
```
- Takes the testbed run folders (`tb_*`) and log files (`step6.log`, `vmstat_*.log`), nothing else.
  The simulator's `sim_*` folders on the Mac are not touched.
- Copies only what is missing or changed: rerun the same command after new runs, or if a copy broke off.
- Runs once and ends; nothing keeps syncing in the background.

## Check first (dry run)
Add `-n` to see what would be copied without copying:
```bash
rsync -avn --include="tb_*/***" --include="*.log" --exclude="*" \
  "<user>@<fedora-ip>:~/Bachelorarbeit/experiment/data/" ~/Bachelorarbeit/experiment/data/
```

## Flags
| Flag | Meaning |
|---|---|
| `-a` | folders recursively, keep timestamps and permissions |
| `-v` | list each file |
| `-n` | dry run: show, don't copy |
| `--include` / `--exclude` | which files to take; rules are read in order, the first match wins |

## Notes
- The trailing `/` after `data/` on the Fedora side matters: it copies the *contents* of `data/`, not a folder named `data`.
- Never add `--delete` here: it would remove files on the Mac that are not on the Fedora laptop.
- `data/` is not in Git: keep a backup of the results elsewhere (external drive or cloud folder).
