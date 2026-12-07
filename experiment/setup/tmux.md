# tmux

Keeps programs running on the Fedora laptop when the SSH connection drops or the Mac sleeps.

| What | Command |
|---|---|
| New session named `runs` | `tmux new -s runs` |
| Leave it running (detach) | `Ctrl-b`, then `d` |
| Back into it | `tmux attach -t runs` |
| List sessions | `tmux ls` |
| Scroll up in the output | `Ctrl-b`, then `[`; arrow keys / PgUp; `q` to stop |
| Close it (stops what runs inside!) | `exit` inside, or `tmux kill-session -t runs` |

Install: `sudo dnf install -y tmux`.
