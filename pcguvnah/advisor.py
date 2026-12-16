"""Opt-in explanation. Never parse generated text as instructions."""

import http.client
import json
import re


def local_request(path, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=45)
    try:
        body = None if payload is None else json.dumps(payload)
        conn.request(
            "GET" if body is None else "POST",
            path,
            body,
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Local Ollama rejected the request")
        return json.loads(response.read(1024 * 1024))
    finally:
        conn.close()


def advise(model, s, need, reason):
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", model) or "cloud" in model.lower():
        raise ValueError("Choose a local text model")
    tags = local_request("/api/tags")
    item = next((m for m in tags["models"] if m["name"] == model), None)
    if not item or item.get("remote_model") or item.get("remote_host"):
        raise ValueError("Use the exact installed local model tag")
    info = local_request("/api/show", {"model": model})
    if (
        info.get("remote_model")
        or info.get("remote_host")
        or "completion" not in info.get("capabilities", [])
    ):
        raise ValueError("A local text generation model is required")
    gpu = s["gpu"]
    data = dict(
        cpu_percent=s["cpu"],
        available_mib=s["free"],
        gpu={k: gpu[k] for k in ("busy", "free", "temp")} if gpu else None,
        threads=need.threads,
        ram_mib=need.ram,
        vram_mib=need.vram,
        hold=reason,
    )
    response = local_request(
        "/api/generate",
        dict(
            model=model,
            stream=False,
            think=False,
            options={"num_predict": 128},
            prompt="Explain this job capacity estimate in two short sentences. Suggest a measurement. No commands. "
            + json.dumps(data),
        ),
    )
    return response["response"].strip()[:600] or "No explanation returned."
