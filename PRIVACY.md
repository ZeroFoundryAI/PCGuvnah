# Data boundaries

## Local use

The dashboard displays process names, memory, CPU and drive information. The folder inspector reads directory entries, stops after 10,000 entries, skips common dependency folders and avoids following junctions and symbolic links. A folder with one JSON file may be essential. The inspector only counts.

The app has no analytics or automatic publishing. Local plan execution writes action codes, job numbers, hold reasons, exit status and duration under the PCGuvnah folder in local application data. The action file rotates at the start of a run after crossing 1 MiB. Learning optionally saves numeric memory peaks by broad job category in history.json. Close the app before removing that history to reset estimates. Your own jobs can write output or contact external services. Keep their console output private.

## Session controller

Automatic regulation is off on a fresh install. Local only performs no model calls. When enabled, the controller uses foreground process identity, ownership and session checks, time since last input, process CPU time and priority. It never reads window titles, documents, keystrokes, browser addresses or command lines for activity detection. Matching uses executable names, not a verified publisher identity. Process IDs and creation times used for restoration are transient. No process list is stored in the controller files.

The current broad activity label, recognized primary name from a fixed list, heartbeat, pressure flags, aggregate disk and network rates and counts are in live.json under local application data. Network rates come from byte counters. No destinations or packet contents are collected. The selected mode is in regulation.json. The last 32 policy states are kept in transitions.json without application names or timestamps. Automatic request times are stored separately in codex-budget.json for local rate limiting. Stop the controller before removing local state. No runtime files belong in the repository.

Opening **Choose task** lists visible window owners and known workers for your account and session. Executable names and process IDs appear locally in the picker. The selected process ID and start time pass through a Windows session memory mapping and expire when the task or controller exits. Other programs in the same account may be able to read or change that selection. The priority helper rechecks ownership, session, identity, priority and supported process type before applying a change.

Game detection compares the active program locally against Windows game records and common game installation layouts. Paths and the catalog remain in memory. A manual game selection uses a separate Windows session memory mapping. The controller passes the game process ID and creation time to its frame reader through a local pipe. The heartbeat uses a generic game label and includes the result of the priority request and peak counts of reduced processes. It does not include a game's title or install path.

The desktop widget uses the same local heartbeat. The controller includes the latest aggregate load, a short CPU graph, detected game phase, queue limits, counts by eligible worker name, and up to eight recent events with local times in live.json. The only names in those events come from fixed lists. Widget position and preferences are in widget.json. A local game summary is saved in last-game.json on exit. A supported Intel PresentMon service receives the game's process ID locally while reporting frame durations. Only summary figures and times go into frames.json. No frame captures, application lists or screenshots are saved by the app. No game-specific frame data goes into automatic model requests.

**Auto + Codex** permits requests for persistent pressure while the controller runs, including after the dashboard closes. The fixed prompt contains an activity class such as browser, creative or development, CPU percentage, available memory, a busy-worker count and aggregate GPU usage, temperature and available VRAM if present. Thermal slowdown, disk pressure and task selection are boolean flags. It includes no executable names, process identifiers or timestamps. Only a validated profile label can influence the controller. A change to Local only or Stop and restore disables new automatic requests. Opening an existing installation resumes its saved mode.

## Optional Codex requests

Choosing **Ask Codex** or running `advise` sends a request to OpenAI via your locally authenticated Codex CLI. The app supplies a fixed instruction, CPU use and slot count, available and total RAM, GPU utilization, temperature and free and total VRAM if available, RAM and VRAM reserves, the requested thread and memory amounts, and the local verdict with its reason. It excludes process names, folder and drive data, job arguments, account identifiers, hardware serials, logs and chat history.

The CLI manages authentication and its own environment and service metadata. PCGuvnah uses an ephemeral read-only session in a temporary folder with user configuration ignored, web search off and shell, plugin, hook, app and memory features disabled. The temporary schema contains only the expected response structure and decision. PCGuvnah does not save prompts or responses to its action history. Ephemeral mode is not a guarantee of zero service-side retention. Only use the advisor if you accept your account's data controls. Advice cannot start jobs or change policy.

## Agent access

MCP exposes aggregate resource figures and short-lived reservations to the connected client. Use a trusted client. Keep real job files, lease IDs, model tags, diagnostics, dumps, photos and screenshots out of Git.

## Publishing

Public results are limited to reproducible methods, software versions and numeric workload measurements. Omit names, machine identifiers, serial numbers, personal accounts, addresses, drive letters, file paths, real project data, timestamps from runtime logs and raw command output. Do not include a personal email in Git author or committer metadata.

This checkout uses an allowlist in .gitignore. The publisher runs `python -m pcguvnah.privacy` to check staged content and reachable history for unexpected file types, common identifiers, credentials and unexpected commit attribution. The identity check is specific to the Zero Foundry publication branch. Contributors should use their own public aliases and no-reply addresses, never impersonate the publisher. Git hooks are local to a checkout.

Pattern checks cannot recognize every personal name, private business detail or secret. Review the actual diff, messages and metadata before publishing. Keep direct support correspondence private.
