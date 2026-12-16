"""Only bounded profile labels can affect policy. Model prose is never executed."""

import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

MODEL = "gpt-6.3-astra"

DISABLED = (
    "shell_tool",
    "unified_exec",
    "view_image",
    "apps",
    "plugins",
    "memories",
    "hooks",
    "multi_agent",
)
REASONS = {
    "Foreground CPU reserve",
    "Foreground GPU pressure",
    "Foreground RAM pressure",
    "Foreground disk pressure",
    "",
    "CPU slots reserved",
    "CPU busy",
    "RAM reserve",
    "Exclusive GPU job",
    "GPU sensor offline",
    "GPU cooling",
    "GPU busy",
    "VRAM reserve",
}


def executable():
    # Only run a native executable from an absolute PATH directory, never a shell shim.
    for folder in os.get_exec_path():
        path = Path(folder.strip('"'))
        if not path.is_absolute() or path.resolve() == Path.cwd().resolve():
            continue
        binary = path / ("codex.exe" if os.name == "nt" else "codex")
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
        if os.name == "nt" and (path / "codex.cmd").is_file():
            npm = path / "node_modules" / "@openai" / "codex"
            for root in (npm / "node_modules" / "@openai" / "codex-win32-x64", npm):
                native = (
                    root / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
                )
                if native.is_file():
                    return str(native)
    raise RuntimeError("Install the Codex CLI, then run codex login with ChatGPT.")


def numeric(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a numeric measurement")
    return value


def payload(state, need, reason, policy):
    if reason not in REASONS:
        raise ValueError("Unknown policy decision")
    gpu = state["gpu"]
    return dict(
        cpu_pct=numeric(state["cpu"]),
        cpu_slots=numeric(policy.slots),
        total_ram_mib=numeric(state["total"]),
        available_ram_mib=numeric(state["free"]),
        ram_reserve_mib=numeric(policy.reserve),
        gpu={k: numeric(gpu[k]) for k in ("busy", "free", "total", "temp")}
        if gpu
        else None,
        vram_reserve_mib=512,
        requested_threads=numeric(need.threads),
        requested_ram_mib=numeric(need.ram),
        requested_vram_mib=numeric(need.vram),
        decision="HOLD" if reason else "FITS",
        reason=reason,
    )


def codex(prompt, decision):
    binary = executable()
    choices = list(decision) if isinstance(decision, tuple) else [decision]
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "decision": {"type": "string", "enum": choices},
            "why": {"type": "string"},
            "next_measurement": {"type": "string"},
        },
        "required": ["decision", "why", "next_measurement"],
    }
    # Let Codex own sign-in. Never read, copy or attach credentials.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "HOME",
            "HOMEDRIVE",
            "HOMEPATH",
            "TEMP",
            "TMP",
            "TMPDIR",
            "PATHEXT",
            "COMSPEC",
            "CODEX_HOME",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMDATA",
            "LANG",
            "LC_ALL",
        }
    }
    try:
        with TemporaryDirectory(prefix="pcg-") as folder:
            opts = dict(
                cwd=folder,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            login = subprocess.run(
                [binary, "login", "status"],
                stdin=subprocess.DEVNULL,
                timeout=12,
                **opts,
            )
            if (
                login.returncode
                or "logged in using chatgpt"
                not in (login.stdout + login.stderr).lower()
            ):
                raise RuntimeError(
                    "Run codex login and choose ChatGPT before requesting advice."
                )
            Path(folder, "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            args = [
                binary,
                "--ask-for-approval",
                "never",
                "exec",
                "--ephemeral",
                "--ignore-user-config",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--model",
                MODEL,
                "-c",
                'web_search="disabled"',
                "-c",
                "project_doc_max_bytes=0",
                "--output-schema",
                "schema.json",
                "--color",
                "never",
            ]
            for name in DISABLED:
                args.extend(["--disable", name])
            result = subprocess.run([*args, "-"], input=prompt, timeout=90, **opts)
            if result.returncode:
                raise RuntimeError(
                    "Codex unavailable. Check CLI version, ChatGPT model access, connection and usage limits."
                )
            reported = [
                line.split(":", 1)[1].strip()
                for line in result.stderr.splitlines()
                if line.startswith("model:")
            ]
            if reported != [MODEL]:
                raise RuntimeError(
                    "Codex could not confirm the requested model. No advice shown."
                )
            answer = json.loads(result.stdout)
            if not isinstance(answer, dict) or answer.get("decision") not in choices:
                raise ValueError("Unexpected decision")
            parts = [answer.get(k) for k in ("why", "next_measurement")]
            if not all(
                isinstance(x, str) and x.strip() and len(x) <= 400 for x in parts
            ):
                raise ValueError("Malformed response")
            if isinstance(decision, tuple):
                return answer["decision"]
            return " ".join(" ".join(x.split()) for x in parts)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Codex timed out. Scheduling is still available.") from None
    except (OSError, ValueError):
        raise RuntimeError(
            "No usable Codex response. The local decision is unchanged."
        ) from None


def advise(state, need, reason, policy):
    data = payload(state, need, reason, policy)
    prompt = (
        "You are the PCGuvnah workstation advisor. Use only the following measurements. "
        "Do not use tools, inspect files, give commands, or modify anything. Preserve the local decision. "
        "In why, explain the decisive resource using concrete numbers in one short sentence. "
        "In next_measurement, give one concrete next step with a measurable target. "
        "If demand plus reserve exceeds total capacity, explain why waiting cannot help and suggest a smaller target. "
        "Use under 55 words total. GPU free and total are MiB, busy is percent, temp is Celsius. "
        "Zero VRAM means a CPU-only job. This is a snapshot and does not reserve resources.\n"
        + json.dumps(data, allow_nan=False)
    )
    return codex(prompt, data["decision"])
