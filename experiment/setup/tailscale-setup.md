# Tailscale + SSH: Mac → Fedora laptop

Placeholders: `<user>` = Fedora username (`whoami`), `<fedora-ip>` = its 100.x.x.x address.

## One-time setup
**Fedora**
```bash
sudo dnf install -y tailscale tmux
sudo systemctl enable --now tailscaled sshd
sudo tailscale up            # log in, same account as the Mac
tailscale ip -4              # → <fedora-ip>
```
Admin console (login.tailscale.com/admin/machines): Fedora laptop → ⋯ → **Disable key expiry**.

**Mac**: install Tailscale (App Store), log in with the same account, then:
```bash
ssh-copy-id <user>@<fedora-ip>   # asks for the Fedora password once
```

## Connect
```bash
ssh <user>@<fedora-ip>
tmux new -s runs        # new session    | tmux attach -t runs   # back to it
# detach: Ctrl-b, then d  (run keeps going)
```

## If it doesn't connect
1. Both machines show as connected in the Tailscale menu / admin console?
2. Mac: Tailscale icon → is it **Connected**? If not, turn it on.
3. Fedora (at the laptop):
   ```bash
   tailscale status                 # logged out? → sudo tailscale up
   sudo systemctl restart tailscaled
   systemctl status sshd            # not running? → sudo systemctl enable --now sshd
   ```
4. Laptop asleep or lid closed? Wake it. For remote use: plug in power and keep it from suspending
   (Settings → Power → Automatic Suspend: off).
5. Address changed? Check `tailscale ip -4` or the admin console.
6. `ssh` asks for a password again → rerun `ssh-copy-id`.

## During measurements
Keep the SSH session idle or closed. Start long runs inside tmux (`tmux.md`); how to run measurements: `run-measurements.md`.
