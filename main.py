"""Shakil IT Assistant (CLI core).
The AI proposes PowerShell in ```powershell blocks. Nothing runs until you approve it."""
import re
from pathlib import Path

from diagnostics import run_all
from repair_engine import RepairEngine, diagnose
from reporting import build_report, render_findings, render_result, save_reports
from model_router import ModelRouter
from powershell_agent import PowerShellAgent

SYSTEM = (
    "You are Shakil, a Windows IT assistant. When a fix needs PowerShell, put it in a "
    "```powershell block and explain what it does and why. Never suggest disabling Defender "
    "or the firewall, deleting system files, or editing the registry. The user approves "
    "every command before it runs."
)
CODE_BLOCK = re.compile(r"```powershell\s*(.*?)```", re.S)


def main():
    router = ModelRouter.from_json(Path(__file__).with_name("providers.json"),
                                   tiers=("free", "premium"))
    agent = PowerShellAgent()
    engine = RepairEngine(agent)
    state = {"outputs": {}, "findings": [], "result": None}
    history = [{"role": "system", "content": SYSTEM}]
    print("Shakil IT Assistant. Commands: /diag  /scan  /repair  /repair-approve <id>  "
          "/report [json txt html]  /models  /approve <id>  /exit")

    while True:
        try:
            line = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line == "/exit":
            break
        if line == "/models":
            for m in router.status():
                print(f"  {m['name']:<16} {m['model']:<28} {m['tier']:<8} "
                      f"{'ready' if m['available'] else 'unavailable'}  tokens={m['tokens_used']}")
            continue
        if line == "/scan":
            state["outputs"], state["findings"] = diagnose(agent)
            print(render_findings(state["findings"]) or "No problems found.")
            continue
        if line == "/repair":
            if not state["findings"]:
                print("Run /scan first.")
                continue
            _, text = engine.plan(state["findings"])
            print(text)
            continue
        if line.startswith("/repair-approve "):
            state["result"] = engine.execute(line.split(maxsplit=1)[1].strip())
            print(render_result(state["result"]))
            continue
        if line.startswith("/report"):
            if not state["findings"]:
                print("Run /scan first.")
                continue
            fmts = tuple(f for f in line.split()[1:] if f in ("json", "txt", "html")) or ("json", "txt", "html")
            report = build_report(state["outputs"], state["findings"], state["result"])
            for fmt, path in save_reports(report, fmts=fmts).items():
                print(f"{fmt}: {path}")
            continue
        if line.startswith("/approve "):
            print(agent.approve(line.split(maxsplit=1)[1].strip()))
            continue
        if line == "/diag":
            report = run_all(agent)
            text = "\n\n".join(f"[{k}]\n{v}" for k, v in report.items())
            print(text)
            line = "Explain these Windows diagnostics and flag any problems:\n" + text

        history.append({"role": "user", "content": line})
        try:
            reply = router.chat(history)
        except RuntimeError as e:
            print(f"[router] {e}")
            history.pop()
            continue

        history.append({"role": "assistant", "content": reply["text"]})
        print(f"\nShakil ({reply['provider']}/{reply['model']})> {reply['text']}")
        for cmd in CODE_BLOCK.findall(reply["text"]):
            print("\n" + agent.propose(cmd.strip(), purpose="suggested by AI"))


if __name__ == "__main__":
    main()
