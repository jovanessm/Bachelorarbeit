# Running measurements on the Fedora laptop

Connect via SSH (`tailscale-setup.md`) and start anything longer than a few minutes inside tmux (`tmux.md`).
All commands run in `~/Bachelorarbeit/experiment`.

## Once per machine (Fedora laptop)
```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target   # never sleep during runs
echo "blacklist nouveau" | sudo tee /etc/modprobe.d/blacklist-nouveau.conf          # NVIDIA driver crashed at every start
sudo grubby --update-kernel=ALL --args="rd.driver.blacklist=nouveau modprobe.blacklist=nouveau"
sudo dracut --force
sudo timedatectl set-local-rtc 0                                                      # hardware clock in UTC
```
Check after a start: `systemctl is-enabled suspend.target` → masked; `journalctl -k -b --no-pager | grep -E -i "soft lockup|BUG:|page fault" || echo clean`.

## Before each measurement session
```bash
cd ~/Bachelorarbeit && git pull && cd experiment
sudo cpupower frequency-set -g performance   # resets on every reboot
uv run pytest -q                             # all tests must pass
```
Commit and push on the Mac first: each run records the git commit in `metadata.json`
(`+dirty` if the code had uncommitted changes).

Container limits (once per machine setup, should print 65536 and 4096):
```bash
docker compose -f testbed/docker-compose.yml up -d && sleep 5
docker exec testbed-backend-1 sh -c 'ulimit -n; cat /proc/sys/net/core/somaxconn'
docker compose -f testbed/docker-compose.yml down
```

## One run
```bash
taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s01.yaml
```
- Starts fresh containers, runs the scenario (30 s warm-up, trigger, 120 s observation, 5 s grace), stops them.
- Results in `data/<run_id>/`: CSV tables, `metadata.json`, `per_run.csv`, `run.png`; verdict and day-1 checks printed.
- `--extended`: same scenario with 10 min observation (`<run_id>_ext`), then reclassifies the normal run.
- `taskset -c 3`: the generator runs on CPU 3; backend (CPU 1) and gateway (CPU 2) are pinned in the compose file.
- `--spawn` (plain processes instead of Docker) is for development on the Mac only.

## Step 6: all spike runs (~1 h, inside tmux)
```bash
vmstat 1 > data/vmstat_step6.log &           # host CPU alongside
for f in scenarios/spike/*.yaml; do
  taskset -c 3 uv run python -m runner.run_one "$f" | tee -a data/step6.log
done
for s in 1 2 3; do
  taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s0$s.yaml --extended | tee -a data/step6.log
done
kill %1                                      # stop vmstat
```
Progress: `grep "^==" data/step6.log`. Summary afterwards:
```bash
grep -E "^==|outcome|last 30 s|drain|day-1" data/step6.log
```

## Copy results to the Mac
See `rsync.md`.

## If a run fails or is interrupted
Its folder is renamed to `data/<run_id>_failed/` (data kept, not judged). Rerun the same command.
An existing `data/<run_id>/` is never overwritten.

## During measurements
- Leave the laptop alone: no other programs, SSH session idle.
- Lid open or good airflow (heat throttles the CPU), plugged in, no automatic suspend.
