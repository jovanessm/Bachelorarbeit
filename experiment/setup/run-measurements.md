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

## Batches (step 12)
Always inside tmux. The batch checks the CPU governor itself and refuses to start without `performance`.
```bash
taskset -c 3 uv run python -m runner.run_batch tb <name> <scenario files or folders> --seed <n>
```
- Runs one scenario after another in shuffled order (seed recorded), then the extended runs.
- Flagged runs (host CPU, generator lag, idle latency) and failed runs are repeated at the end (`_rerun1`, `_rerun2`), then given up.
- **After a crash, reboot or kill:** run `sudo cpupower frequency-set -g performance`, then the same command again. It continues where it stopped; the interrupted run is kept as `<run_id>_failed`.
- A new batch refuses to start if run folders with its run_ids already exist (move old pilot runs away first).
- Simulator: `uv run python -m runner.run_batch sim <name> scenarios/sim_trigger/ scenarios/sim_healthy/` (parallel, minutes).

**Progress overnight** (a short SSH login and one command do not disturb the runs):
```bash
tail -n 5 data/batches/<name>/progress.csv
```
Do **not** rsync, build or run anything else while a batch runs (rsync uses CPU and disk for many seconds). Copy results after the batch has finished. If it cannot wait: `rsync --rsync-path="taskset -c 0,4 nice -n 19 rsync" …` (core 0, low priority).

### Step 12 check: kill and resume (~30 min)
```bash
taskset -c 3 uv run python -m runner.run_batch tb runner_check scenarios/runner_check/ --seed 1
```
1. While the 3rd run is going, from a second SSH session: `pkill -9 -f "runner.run_batch|runner.run_one"` (crash).
2. Resume with the same command. Between two runs (right after a `[n/10]` line), press Ctrl-C once.
3. Resume again and let it finish (incl. one extended baseline run, ~11 min).
4. Send me `data/batches/runner_check/order.csv`, `progress.csv` and `ls -d data/tb_*_s9[01]*`.

## Copy results to the Mac
See `rsync.md`.

## If a run fails or is interrupted
Its folder is renamed to `data/<run_id>_failed/` (data kept, not judged). Rerun the same command.
An existing `data/<run_id>/` is never overwritten.

## During measurements
- Leave the laptop alone: no other programs, SSH session idle.
- Lid open or good airflow (heat throttles the CPU), plugged in, no automatic suspend.
