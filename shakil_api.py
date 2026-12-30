"""Shakil local API (FastAPI sidecar). The desktop UI calls this; it is not a network service.

- Binds to 127.0.0.1 only, on a free port chosen at launch.
- A random token is generated at each launch. Every endpoint except /health requires it.
- Reuses the existing core: diagnose(), RepairEngine (approval-gated), build_report, ModelRouter.
- API keys are write-only: they go to the OS credential store (keyring) and are never returned.
- Repairs run only after POST /repair/{id}/approve with confirm == "APPROVE".
"""
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

import capture_fixtures as cf
from main import SYSTEM
from model_router import ModelRouter, Provider
from parsers import parse_result
from powershell_agent import PowerShellAgent
from repair_engine import RepairEngine, diagnose
from reporting import build_report, save_reports

VERSION = "0.7.0"
KEYRING_SERVICE = "Shakil-IT-Assistant"
HARDWARE_IDS = ["os", "cpu", "ram", "gpu", "disks", "volumes"]
REPORT_NAME = re.compile(r"^shakil-report-[0-9-]+\.(json|txt|html)$")
PLAN_ID = re.compile(r"^[0-9a-f]{6}$")
SETTINGS_DEFAULTS = {"theme": "dark", "first_run_done": False}
REPORT_TYPES = {"json": "application/json", "txt": "text/plain", "html": "text/html"}


def default_data_dir():
    override = os.environ.get("SHAKIL_DATA_DIR")  # used by integration tests
    if override:
        return Path(override)
    return Path(os.environ.get("APPDATA") or Path.home()) / "Shakil"


def key_env(name):
    return "SHAKIL_KEY_" + name.upper().replace("-", "_")


def _keyring():
    """Windows Credential Manager via the keyring package. None if it is not installed."""
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def _keyring_get(name):
    """Read a saved key. Any credential-store failure (no backend, locked store) reads as 'no key'
    so that listing providers or chatting never fails because of the store."""
    kr = _keyring()
    if kr is None:
        return None
    try:
        return kr.get_password(KEYRING_SERVICE, name)
    except Exception:
        return None


class ProviderIn(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]{2,32}$")
    base_url: str = Field(max_length=200)
    model: str = Field(min_length=1, max_length=120)
    tier: str = Field(default="free", pattern=r"^(free|premium)$")
    priority: int = Field(default=100, ge=1, le=1000)

    @field_validator("base_url")
    @classmethod
    def https_only(cls, v):
        if not (v.startswith("https://") or v.startswith("http://localhost")
                or v.startswith("http://127.0.0.1")):
            raise ValueError("base_url must use https (or localhost for a local model)")
        return v.rstrip("/")


class KeyIn(BaseModel):
    api_key: str = Field(min_length=8, max_length=300)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ApproveIn(BaseModel):
    confirm: str = Field(max_length=20)


class ReportIn(BaseModel):
    formats: list[str] = Field(default_factory=lambda: ["json", "txt", "html"])

    @field_validator("formats")
    @classmethod
    def known_formats(cls, v):
        if not v or any(f not in REPORT_TYPES for f in v):
            raise ValueError("formats must be a non-empty subset of json, txt, html")
        return v


class SettingsIn(BaseModel):
    theme: str | None = Field(default=None, pattern=r"^(dark|light)$")
    first_run_done: bool | None = None


def create_app(token, data_dir=None, agent=None):
    data_dir = Path(data_dir or default_data_dir())
    data_dir.mkdir(parents=True, exist_ok=True)
    agent = agent or PowerShellAgent()
    engine = RepairEngine(agent)
    providers_file = data_dir / "providers.json"
    settings_file = data_dir / "settings.json"
    report_dir = data_dir / "reports"
    lock = threading.Lock()
    st = {"router": None, "findings": [], "outputs": {}, "result": None, "history": []}

    def read_json(path, default):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def write_json(path, obj):
        path.write_text(json.dumps(obj, indent=2), encoding="utf-8")

    def providers():
        return read_json(providers_file, [])

    def build_router(only=None):
        objs = []
        for p in providers():
            if only is not None and p["name"] != only:
                continue
            env = key_env(p["name"])
            key = _keyring_get(p["name"])
            if key:
                os.environ[env] = key
            else:
                os.environ.pop(env, None)
            objs.append(Provider(name=p["name"], base_url=p["base_url"], model=p["model"],
                                 api_key_env=env, tier=p.get("tier", "free"),
                                 priority=p.get("priority", 100)))
        return ModelRouter(objs, tiers=("free", "premium")) if objs else None

    def get_router():
        if st["router"] is None:
            st["router"] = build_router()
        return st["router"]

    def auth(x_shakil_token: str = Header(default="")):
        if not hmac.compare_digest(x_shakil_token.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="missing or invalid token")

    guard = [Depends(auth)]
    app = FastAPI(title="Shakil API", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/hardware", dependencies=guard)
    def hardware():
        out = {}
        for cid, cmd, parser in cf.CAPTURE_COMMANDS:
            if cid in HARDWARE_IDS:
                raw = agent.run_trusted(cmd)
                out[cid] = parse_result(cid, raw, agent.last_meta.get(cmd), parser=parser).to_dict()
        return out

    def read_components(ids):
        table = {cid: (cmd, parser) for cid, cmd, parser in cf.CAPTURE_COMMANDS}
        out = {}
        for cid in ids:
            cmd, parser = table[cid]
            raw = agent.run_trusted(cmd)
            out[cid] = parse_result(cid, raw, agent.last_meta.get(cmd), parser=parser).to_dict()
        return out

    @app.get("/security", dependencies=guard)
    def security():
        # Read-only: reports Defender and firewall state. Shakil never changes these settings.
        return read_components(["defender", "firewall"])

    @app.get("/network", dependencies=guard)
    def network():
        return read_components(["internet", "dns"])

    @app.post("/scan", dependencies=guard)
    def scan():
        outputs, findings = diagnose(agent)
        with lock:
            st["outputs"], st["findings"], st["result"] = outputs, findings, None
        return {"findings": [f.summary() for f in findings]}

    @app.post("/repair/plan", dependencies=guard)
    def plan():
        if not st["findings"]:
            raise HTTPException(status_code=409, detail="Run a scan first.")
        pid, text = engine.plan(st["findings"])
        return {"plan_id": pid, "text": text}

    @app.post("/repair/{plan_id}/approve", dependencies=guard)
    def approve(plan_id: str, body: ApproveIn):
        if body.confirm != "APPROVE":
            raise HTTPException(status_code=400, detail="Type APPROVE to confirm this repair.")
        if not PLAN_ID.match(plan_id):
            raise HTTPException(status_code=404, detail="Unknown plan.")
        result = engine.execute(plan_id)
        if "error" in result:
            code = 403 if "Administrator" in result["error"] else 404
            raise HTTPException(status_code=code, detail=result["error"])
        with lock:
            st["result"] = result
        return result

    @app.post("/reports", dependencies=guard)
    def create_report(body: ReportIn):
        if not st["outputs"] and not st["findings"]:
            raise HTTPException(status_code=409, detail="Run a scan first.")
        report = build_report(st["outputs"], st["findings"], st["result"])
        paths = save_reports(report, folder=report_dir, fmts=tuple(body.formats))
        return {"files": [Path(p).name for p in paths.values()]}

    @app.get("/reports", dependencies=guard)
    def list_reports():
        if not report_dir.exists():
            return []
        return sorted(p.name for p in report_dir.iterdir() if REPORT_NAME.match(p.name))

    @app.get("/reports/{name}", dependencies=guard)
    def get_report(name: str):
        if not REPORT_NAME.match(name) or not (report_dir / name).is_file():
            raise HTTPException(status_code=404, detail="Unknown report.")
        media = REPORT_TYPES[name.rsplit(".", 1)[1]]
        return Response(content=(report_dir / name).read_text(encoding="utf-8"), media_type=media)

    @app.get("/activity", dependencies=guard)
    def activity(limit: int = 100):
        limit = max(1, min(limit, 500))
        with agent._db_lock:
            rows = agent.db.execute(
                "SELECT ts, action, command, result FROM audit ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [{"time": ts, "action": a, "command": c, "result": r[:300]} for ts, a, c, r in rows]

    @app.get("/models", dependencies=guard)
    def models():
        status = {s["name"]: s for s in (get_router().status() if get_router() else [])}
        out = []
        for p in providers():
            saved = bool(_keyring_get(p["name"]))
            s = status.get(p["name"], {})
            out.append({"name": p["name"], "model": p["model"], "base_url": p["base_url"],
                        "tier": p.get("tier", "free"), "priority": p.get("priority", 100),
                        "key_saved": saved, "available": bool(s.get("available")),
                        "tokens_used": s.get("tokens_used", 0)})
        return out

    @app.post("/models", dependencies=guard, status_code=201)
    def add_model(body: ProviderIn):
        with lock:
            cfg = [p for p in providers() if p["name"] != body.name]
            cfg.append(body.model_dump())
            write_json(providers_file, cfg)
            st["router"] = None
        return {"name": body.name}

    @app.put("/models/{name}/key", dependencies=guard)
    def set_key(name: str, body: KeyIn):
        if name not in {p["name"] for p in providers()}:
            raise HTTPException(status_code=404, detail="Unknown provider.")
        kr = _keyring()
        if kr is None:
            raise HTTPException(status_code=503, detail="Secure key storage is unavailable on this PC.")
        try:
            kr.set_password(KEYRING_SERVICE, name, body.api_key)
        except Exception:
            raise HTTPException(status_code=503, detail="Secure key storage failed. Check Windows Credential Manager.")
        with lock:
            st["router"] = None
        return {"saved": True}

    @app.delete("/models/{name}", dependencies=guard)
    def delete_model(name: str):
        cfg = providers()
        new = [p for p in cfg if p["name"] != name]
        if len(new) == len(cfg):
            raise HTTPException(status_code=404, detail="Unknown provider.")
        write_json(providers_file, new)
        kr = _keyring()
        if kr:
            try:
                kr.delete_password(KEYRING_SERVICE, name)
            except Exception:
                pass
        with lock:
            st["router"] = None
        return {"deleted": name}

    @app.post("/models/{name}/test", dependencies=guard)
    def test_model(name: str):
        r = build_router(only=name)
        if r is None:
            raise HTTPException(status_code=404, detail="Unknown provider.")
        start = time.monotonic()
        try:
            out = r.chat([{"role": "user", "content": "Reply with the word OK."}])
            return {"ok": True, "latency_ms": int((time.monotonic() - start) * 1000),
                    "reply": out["text"][:80]}
        except RuntimeError as e:
            return {"ok": False, "latency_ms": int((time.monotonic() - start) * 1000), "error": str(e)[:300]}

    @app.post("/chat", dependencies=guard)
    def chat(body: ChatIn):
        r = get_router()
        if r is None:
            raise HTTPException(status_code=409, detail="No AI provider is configured. Add one in Model Manager.")
        with lock:
            st["history"].append({"role": "user", "content": body.message})
            msgs = [{"role": "system", "content": SYSTEM}] + st["history"][-20:]
        try:
            out = r.chat(msgs)
        except RuntimeError as e:
            with lock:
                st["history"].pop()
            raise HTTPException(status_code=503, detail=str(e))
        with lock:
            st["history"].append({"role": "assistant", "content": out["text"]})
        agent.log("chat", "chat", f"{out['provider']}/{out['model']}")
        # Replies are text only. Commands in a reply are never run from here.
        return {"reply": out["text"], "provider": out["provider"], "model": out["model"]}

    @app.get("/settings", dependencies=guard)
    def get_settings():
        return {**SETTINGS_DEFAULTS, **read_json(settings_file, {})}

    @app.put("/settings", dependencies=guard)
    def put_settings(body: SettingsIn):
        cur = {**SETTINGS_DEFAULTS, **read_json(settings_file, {})}
        cur.update({k: v for k, v in body.model_dump().items() if v is not None})
        write_json(settings_file, cur)
        return cur

    return app


def main():
    token = secrets.token_urlsafe(32)
    # Bind and listen BEFORE printing the port, so the port is never announced before it accepts connections.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    # The desktop shell reads this one line from stdout to learn the port and token.
    print(json.dumps({"port": port, "token": token, "version": VERSION}), flush=True)
    server = uvicorn.Server(uvicorn.Config(create_app(token), log_level="warning"))
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
