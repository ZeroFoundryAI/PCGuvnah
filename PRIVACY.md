# Data boundaries

## Local use

The dashboard displays process names, memory, CPU and drive information. The folder inspector reads directory entries, stops after 10,000 entries, skips common dependency folders and avoids following junctions and symbolic links. A folder with one JSON file may be essential. The inspector only counts.

The app has no analytics or automatic publishing. Local plan execution writes action codes, job numbers, hold reasons, exit status and duration under the PCGuvnah folder in local application data. The action file rotates at the start of a run after crossing 1 MiB. Learning optionally saves numeric memory peaks by broad job category in history.json. Close the app before removing that history to reset estimates. Your own jobs can write output or contact external services. Keep their console output private.

Only the local explanation button contacts Ollama. MCP exposes aggregate resource figures and short-lived reservations to the connected client. Use a trusted client. Keep real job files, lease IDs, model tags, diagnostics, dumps, photos and screenshots out of Git.

## Publishing

Public results are limited to reproducible methods, software versions and numeric workload measurements. Omit names, machine identifiers, serial numbers, personal accounts, addresses, drive letters, file paths, real project data, timestamps from runtime logs and raw command output. Do not include a personal email in Git author or committer metadata.

This checkout uses an allowlist in .gitignore. The publisher runs `python -m pcguvnah.privacy` to check staged content and reachable history for unexpected file types, common identifiers, credentials and unexpected commit attribution. The identity check is specific to the Zero Foundry publication branch. Contributors should use their own public aliases and no-reply addresses, never impersonate the publisher. Git hooks are local to a checkout.

Pattern checks cannot recognize every personal name, private business detail or secret. Review the actual diff, messages and metadata before publishing. Keep direct support correspondence private.
