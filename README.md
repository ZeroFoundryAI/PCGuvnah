# PCGuvnah

**PCGuvnah is an active resource switcher for Windows with optional AI backup from Codex.** It aims to keep the app you're using responsive when several programs compete for the same PC.

Turn on **Auto** and switch from a video editor to a game, then back to the editor. PCGuvnah follows the active window, temporarily lowers the CPU priority of eligible background work and releases game-specific changes when you switch away. To keep a render, build or agent job in focus while you work elsewhere, use **Choose task** in the desktop widget.

| What happens | How PCGuvnah responds |
|---|---|
| You change windows | The local controller reassesses priorities. It can ask Windows to favor a supported app and checks whether the change succeeded. |
| CPU, RAM or GPU capacity runs low | It can delay new jobs in its managed queue. During a game, it can also lower memory priority and request efficiency mode for eligible background apps. |
| Resource pressure persists | With **Auto + Codex**, the controller can automatically ask Codex to choose a balanced or focus profile. Local scheduling continues while it waits. Games and pinned tasks already use focus, so AI requests pause. |

**Local only** works without a cloud account or AI model. Both modes run under your Windows account without an administrator prompt or a background service. The widget shows what changed. Results depend on the workload and which changes Windows permits.

[See the benchmark results and tradeoffs](BENCHMARK.md) · [Read what stays local and what Codex receives](PRIVACY.md)

## Start on Windows

Use Python 3.12–3.14 with Tk. From the project folder in PowerShell run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Launch.cmd
```

Launch.cmd prefers the project environment and falls back to Python on PATH. For the CLI examples below, activate that environment or substitute its interpreter for `python`.

| Dashboard | What you can do |
|---|---|
| Auto | Start automatic regulation with Codex or in local-only mode. Check live reservations and the number of workers at reduced priority. Stop and restore at any time. |
| Workstation | Inspect CPU, RAM, GPU, VRAM, GPU temperature, disk activity, volume space and top processes. Sort by CPU or RAM. Count single-JSON folders without opening file contents. |
| Job planner | Estimate whether one job fits right now. Ask Codex to explain a single snapshot and suggest a measurable next step. |
| Run queue | Open a trusted plan, review every command, then run or stop the queue. |
| Compare runs | Compare the same six searches under both policies. Expect high CPU use for four pairs plus warm-up. |

## Automatic regulation

Choose **Auto → Auto + Codex** once, or **Local only** to run the controller offline. A new installation defaults to off. The controller runs in the current Windows user session after the dashboard closes. Reopening the dashboard resumes the last enabled mode if needed. There is no startup shortcut or Windows service. **Stop and restore** disables monitoring and returns changed priorities to normal. An in-flight Codex request may finish.

The same controls are available in PowerShell. Run one command at a time.

```powershell
python -m pcguvnah auto status
python -m pcguvnah auto codex
python -m pcguvnah auto local
python -m pcguvnah auto off
```

### Desktop widget

Choose **Widget** in the dashboard or run **python -m pcguvnah widget**. Drag the panel, toggle **On top**, or expand **Details** for recent actions, disk and network throughput and the advisor state. Closing the widget leaves the controller running and saves the choice. Reopening the dashboard resumes the saved widget when Auto is enabled. A missing heartbeat shows as offline. The widget retries the saved controller mode while enabled.

**Choose task** selects a window owner or supported worker for the current session. The selector shows local executable names and process IDs so you can distinguish multiple workers. The choice follows one process until it exits, Auto stops or you click **Follow active**. A reused process ID does not inherit the choice. The panel distinguishes a selection from an actual CPU priority increase. **On top** only changes the panel’s position relative to other windows.

From the terminal use `python -m pcguvnah focus 1234` with the running task's numeric process ID, or `python -m pcguvnah focus follow` to return to the active window.

A queue reserve applies to new managed tasks. It does not assign exclusive cores to an application. The worker count shows acknowledged Windows priority changes. A worker can enter and leave the count repeatedly. Zero means no worker is currently reduced.

### Game

**GAME** follows the foreground game, regardless of title. The controller checks local Windows game records, common game installation folders and packaged engine layouts. Launchers, chat, recording and desktop apps are excluded. Detection is best effort. If Windows misses a game, open **Choose task**, select its window, then choose **Use as game**. This clears an explicit task pin and marks that running process until it exits, Auto stops or you select **Auto games**. In the terminal use `python -m pcguvnah game 1234` with the window owner's process ID or `python -m pcguvnah game auto` to clear that designation.

Switching away restores the foreground-only changes. Returning to the game reactivates them. Switching directly to another game starts a fresh frame summary. **Use task** remains available for editors, renderers, agents and other priority work that needs to stay selected across window changes.

- The managed queue leaves about one third of CPU slots available for background jobs, at least one. New managed background GPU jobs wait. Other managed background launches wait below 4 GiB available memory and resume at 4.5 GiB subject to the base policy. A live game hold suspends the admission timeout. Stop still works.
- While the game window is in front, the helper asks Windows to move the client from Normal to Above Normal CPU priority. It checks the actual priority before reporting success. If Windows denies the request, the background controls continue independently. There is no elevation, injection or change to game files, anti-cheat, driver settings, FPS limits or network configuration.
- During foreground gameplay, busy Chrome, Edge, Firefox, Brave, ChatGPT, Claude, Codex, VS Code and Cursor processes can move from Normal to Below Normal at 0.5% of total CPU per process. Each qualifying burst refreshes a six-second hold. The eight-process limit includes the usual workers. Browser audio and calls in those applications may also be affected. Discord, Teams, Zoom, OBS, game launchers and Windows services are outside this additional list.
- Below 2 GiB available RAM in foreground gameplay, the helper can also lower the Windows memory priority of workers it has already reduced. It changes only Normal to Below Normal. This is a hint for newly added memory pages. It never empties a working set or pages out an entire app. It tries to restore the hint when available RAM reaches 2.5 GiB, the CPU lease ends, the window changes or Auto stops. It leaves a priority the user changed alone.
- Under the same memory pressure, Windows [EcoQoS](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setprocessinformation) can also reduce the energy use of eligible background desktop processes. This applies only after PCGuvnah has lowered CPU and memory priority and verified the memory setting. It skips explicit power policies. Background work may run more slowly. The helper restores automatic power management on release if its setting remains in effect.
- After switching away, expand **Details** to see the last game priority result and peak CPU, RAM and Eco process counts. **Access denied** means Windows refused the priority request. Reading an application's priority does not imply permission to change it. There is no attempt to force the change. The RAM count measures processes rather than memory reclaimed.
- The helper checks for a switch away from the game about every 25 ms between commands. On a switch it attempts to restore both sides immediately, without waiting for the six-second hold. Even if a game is explicitly pinned, these additional changes only apply when its window is in front. The normal policy for the new foreground task can then take effect.
- Two readings at 40% total CPU enable protection against other eligible workers. In addition to workers at 3% CPU, an eligible worker can qualify after two samples at 1.5% or more and stay selected down to 0.75%. Priority changes affect scheduling under competition. They do not assign exclusive cores or recover memory from open applications.
- The widget hides while a game has focus. Switch away to see average displayed FPS, recent frame times, and current resource usage. **Recent spikes** counts frames taking more than twice their own batch's median display time across the last 30 valid batches. This highlights uneven pacing even at high frame rates. A steady 30 FPS menu can produce many frames over 33.3 ms without any such spikes. **Details** keeps that fixed threshold count for the whole session. The dashboard skips its own process and drive scans while the game is in front. **Heat limit** requires a thermal slowdown flag from the NVIDIA driver.
- For FPS the optional [Intel PresentMon service](https://github.com/GameTechDev/PresentMon/blob/v2.5.1/README-Service.md) must already be installed in its standard location with API 3.3. A separate low-priority reader collects displayed frame durations for one matching client and discards ambiguous swap chains, transition samples and nonpositive durations. It does not inject code, add an overlay or install a service. Missing readings do not affect regulation.
- FPS is total frames divided by their display time. **Details** counts roughly one-second batches averaging above 120 FPS. Recent FPS and p99 (the slow end of the frame-time distribution) cover up to 30 valid batches. Switching apps, loading screens and menus can still affect results. For a valid comparison, repeat the same scene with the same apps and settings, alternate control and treatment, and measure both with an independent frame capture. Report lower background throughput as a tradeoff. An FPS change in different scenes does not establish an improvement.

### What changes on the PC

- The controller checks for a window or selection change about every 100 ms between samples. It samples CPU demand, available RAM and workers about every 750 ms while active, every two seconds otherwise. NVIDIA readings refresh about every two seconds in a game, four during other active work and twelve while idle. These are target intervals. Busy systems can take longer.
- One supported primary process can move from Normal to Above Normal when selected or under CPU pressure. The game priority request applies only while a recognized game owns the foreground. Meetings and unrecognized applications are excluded. A selected task keeps the focus profile and reserves roughly half the CPU slots even when the user switches away. Only the selected process receives a possible increase. It does not change every process in a multi-process app.
- **Details** shows combined read and write rates and total network send and receive rates. Two consecutive readings with at least 20 disk operations per second and at least 25 ms average service time hold new managed background starts. The next clear reading releases the disk hold. Network use is measured only. No bandwidth limits are imposed.
- Two consecutive CPU samples at 65% or more trigger foreground protection. Creative, meeting, game, graphics or focus profiles use 50%. A single worker using at least 18% of the machine at 40% total CPU can also trigger protection. After three quiet samples, the CPU reserve clears. After two minutes without input, most categories release protection. Meetings, creative tools and recognized games stay active while focused.
- Up to eight busy same-user, same-session workers can move temporarily from normal to below-normal Windows CPU priority, even if launched outside PCGuvnah. Candidates include Python, Node, encoding, headless or background rendering, compilation, compression and model processes. The exact list is in [priority.py](pcguvnah/priority.py). Outside the game profile a candidate must use at least 3% of total CPU. The foreground process, direct children, ancestors and explicitly marked priority jobs are excluded. A background worker may still be important, especially for local servers. Stop regulation if you prefer throughput.
- A separate helper rechecks identity and creation time, tracks changes in memory, and attempts restoration when a job leaves the target set, on stop, on controller disconnect or after 15 seconds without a heartbeat. It skips jobs whose priority no longer matches its change. Ending both processes forcibly can prevent restoration.
- At 40% CPU during active work the managed queue reserves at least one slot if possible. Sustained contention under focus reserves roughly half. At least one slot remains. Background GPU work waits at 85% utilization, at 65% for a selected task, or below 768 MiB free while active. Thermal gating uses the existing 82/76 °C thresholds. Background launches pause below 2 GiB available RAM until 2.5 GiB returns. Foreground requests still face the base capacity checks. These gates do not reclaim VRAM or impose hard caps on unrelated applications.
- Auto + Codex checks for sustained CPU, memory, disk, GPU or thermal pressure. After six seconds plus four stable samples, the model can choose **balanced** or **focus**. A selected task or active game policy already locks focus, so automatic calls pause. Policy thresholds, worker selection and restoration stay local. Late answers are dropped when the task or pressure changes. Automatic reviews are limited to six attempts in a rolling 24 hours, at least 15 minutes apart. Monitoring continues between calls and during failures. Manual requests are separate. [See exactly what leaves the PC](PRIVACY.md).

## Try a queue

Open **Run queue**, choose `examples/demo.json`, review it and select **Run reviewed jobs**. The four jobs use generated data. Job 1 requests foreground priority. Job numbers start at zero. For a CLI preview followed by an explicit run, use

```powershell
python -m pcguvnah status
python -m pcguvnah plan examples/demo.json
python -m pcguvnah plan examples/demo.json --apply --learn
```

**Treat a plan like an executable.** It runs with your permissions, inherits your environment and can change files. Only use commands you trust. Inspect the entire plan before using --apply. Preview evaluates each request separately. The runner rechecks the live budget and other active requests.

A plan is an array of 1–128 objects. Keep real plans outside this checkout. Use absolute executable paths or `@python` for the current interpreter. The working directory is inherited. Use programs that stay running until their job completes.

| Field | Meaning | Default |
|---|---|---|
| argv | Array of executable and arguments, passed without a shell | Required |
| threads | CPU slots and requested BLAS / OpenMP thread limit | 1 |
| ram | Estimated RAM in MiB | 256 |
| vram | Estimated VRAM in MiB. Zero skips GPU checks. | 0 |
| foreground | Give the job first consideration and normal Windows priority | false |
| exclusive_gpu | Wait for all managed GPU jobs and exclude new ones until exit. Requires positive vram. | false |
| category | index, render, compile, inference or other | other |

The scheduler starts foreground jobs first when they fit. Smaller jobs can pass an oversized request. It uses the physical core count where available, with an affinity limit. Background children start at below-normal Windows priority. Only their own process tree inherits the thread settings. Native libraries can ignore them. Memory budgets control admission and do not enforce hard limits.

Interactive mode holds new jobs at 90% CPU load or below a projected 2 GiB RAM reserve. CLI `--mode batch` uses 97% and 1 GiB. A GPU request also needs 512 MiB of headroom and GPU utilization below the mode threshold. The GPU gate closes at 82 °C and reopens below 76 °C. These are scheduling choices, not hardware safety ratings. The first NVIDIA GPU reported by nvidia-smi is monitored. Missing GPU data holds GPU requests. This version does not bind processes to devices.

The queue subtracts active estimates from available memory, conservatively counting some memory already in use twice. After 45 seconds without progress and with no jobs running, the queue stops. A failed job stops further launches. Stop queue or Ctrl+C prevents new launches. Already launched jobs can finish. Queue settings expire with child processes. Automatic regulation is separate and can temporarily adjust eligible background workers. Neither feature changes drivers, modifies power plans or deletes job outputs. A job's own side effects cannot be undone by the scheduler.

With `--learn`, after three observations for a category the next CLI plan reserves at least 120% of the largest of the last eight sampled private memory peaks. The user estimate is always a floor. This simple estimator skips the other category. Omit the flag to ignore learned values. Samples may miss short peaks or memory used by separate services.

## Optional interfaces

### Ask Codex

Open **Job planner**, enter CPU threads and memory in MiB, then select **Ask Codex**. The response includes a snapshot label so you can compare it with the changing live decision. The command below requests the same advice from the terminal.

```powershell
python -m pcguvnah advise --threads 2 --ram 1024 --vram 4096
```

Install the [Codex CLI](https://developers.openai.com/codex/cli/) on PATH and sign in with ChatGPT using `codex login`. Check with `codex login status`. Requires internet access, ChatGPT access to `gpt-6.3-astra` and available Codex usage. No API key is needed. Each request starts a separate [non-interactive Codex session](https://developers.openai.com/codex/noninteractive/) in a temporary folder. It does not join a chat or run continuously.

The adapter checks the sign-in type, pins the model, verifies the CLI model banner and requires a structured reply matching the local decision. If unavailable or incompatible, the scheduler still works. There is no fallback provider. These manual explanations remain available alongside automatic profile selection. See [privacy](PRIVACY.md) before use.

### Other integrations

- **MCP** – Install `python -m pip install "mcp>=1.26,<2"`. Configure your client to run `python -m pcguvnah mcp` in this directory over stdio. The tools are `capacity_snapshot`, `request_resources` and `release_resources`. A request takes threads, ram_mib, optional vram_mib and a 1–300 second lifetime. Set `foreground=true` only for work the user explicitly prioritized. This bypasses only the extra background holds. A successful request returns a lease to release. Only clients using the same server process share the reservation book. A lease is advisory. It cannot run commands. Separate CLI queues, the GUI and other MCP servers have independent reservation books. They honor the same live controller signal.
- **Blender** – The optional CUDA comparison uses two factory-scene renders. See [benchmark instructions](BENCHMARK.md). To schedule an actual render, use a trusted foreground Blender command with a VRAM estimate in your own plan.

## Verify

```powershell
python -m unittest discover -s tests -v
python -m pcguvnah compare --pairs 8
```

Install the optional MCP and Pillow packages to exercise their tests. See [privacy and publishing](PRIVACY.md). This preview does not run a system service, measure CPU temperatures, change fan settings or manage Docker, WSL, model storage or cache placement.

[GNU GPL version 3](LICENSE)
