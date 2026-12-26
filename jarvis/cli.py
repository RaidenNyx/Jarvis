"""CLI entrypoint for launching the Jarvis HUD server or interactive terminal mode."""

from __future__ import annotations

import argparse
import asyncio
import webbrowser
from typing import Sequence

import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from . import __version__
from .agent import JarvisAgent
from .config import JarvisConfig
from .server import create_app

console = Console()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis",
        description="Voice-enabled personal AI assistant with an audio-reactive HUD (AgentScope 2.0).",
    )
    parser.add_argument("--host", default=None, help="Bind host for the HUD server (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Port for the HUD server (default: 8000)")
    parser.add_argument("--provider", default=None, help="LLM provider override (auto|openai|anthropic|gemini|dashscope|deepseek|ollama)")
    parser.add_argument("--model", default=None, help="Model name override")
    parser.add_argument("--workspace", default=None, help="Workspace directory for file/bash tools")
    parser.add_argument("--cli", action="store_true", help="Run interactive terminal chat instead of the web HUD")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser")
    return parser


def _print_banner(config: JarvisConfig, mode: str, url: str | None = None) -> None:
    active_prov = config.active_provider()
    active_model = config.active_model_name()
    body = Text()
    body.append("J.A.R.V.I.S. ", style="bold cyan")
    body.append(f"v{__version__} · AgentScope 2.0\n", style="dim")
    if active_prov:
        body.append(f"Intelligence : {active_prov} ({active_model})\n", style="green")
    else:
        body.append("Intelligence : Local Command Mode (add an API key in .env or Settings)\n", style="yellow")
    body.append(f"Voice Output : {config.active_tts_backend()}  |  STT: {config.active_stt_backend()}\n", style="cyan")
    body.append(f"Wake Word    : “Hey {config.wake_word}”\n", style="cyan")
    body.append(f"Permissions  : {config.permission_mode}\n", style="cyan")
    if url:
        body.append(f"HUD URL      : {url}", style="bold white")
    else:
        body.append(f"Mode         : {mode}", style="bold white")
    console.print(Panel(body, border_style="cyan", padding=(0, 2)))


async def _run_cli(config: JarvisConfig) -> None:
    agent = JarvisAgent(config)
    _print_banner(config, mode="Interactive Terminal")
    console.print("[dim]Type a command (or 'exit' / 'quit' to close).[/dim]\n")

    while True:
        try:
            user_input = await asyncio.to_thread(console.input, "[bold green]You › [/bold green]")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Shutting down Jarvis.[/dim]")
            break

        text = user_input.strip()
        if not text:
            continue
        if text.lower() in ("exit", "quit", "/quit"):
            break

        pending_confirm = None
        console.print("[bold cyan]Jarvis › [/bold cyan]", end="")
        async for evt in agent.stream_message(text, source="text"):
            etype = evt.get("type")
            if etype == "TEXT_BLOCK_DELTA":
                console.print(evt.get("delta", ""), end="", markup=False)
            elif etype == "TOOL_CALL_START":
                console.print(f"\n  [dim cyan][tool: {evt.get('tool_call_name')}][/dim cyan]", end="")
            elif etype == "REQUIRE_USER_CONFIRM":
                pending_confirm = evt
            elif etype == "ERROR":
                console.print(f"\n  [red]{evt.get('message')}[/red]", end="")
        console.print()

        while pending_confirm:
            tcs = pending_confirm.get("tool_calls", [])
            names = ", ".join(t.get("name", "?") for t in tcs)
            ans = await asyncio.to_thread(
                console.input,
                f"[bold yellow]Approve {names}? [y/N]: [/bold yellow]",
            )
            confirmed = ans.strip().lower() in ("y", "yes", "approve")
            decisions = [{"tool_call_id": t["id"], "confirmed": confirmed} for t in tcs]
            next_pending = None
            console.print("[bold cyan]Jarvis › [/bold cyan]", end="")
            async for evt in agent.stream_confirmation(pending_confirm["reply_id"], decisions):
                if evt.get("type") == "TEXT_BLOCK_DELTA":
                    console.print(evt.get("delta", ""), end="", markup=False)
                elif evt.get("type") == "REQUIRE_USER_CONFIRM":
                    next_pending = evt
            console.print()
            pending_confirm = next_pending


def main(argv: Sequence[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    config = JarvisConfig.from_env(
        workspace_dir=args.workspace,
        provider=args.provider,
        model=args.model,
        host=args.host,
        port=args.port,
    )

    if args.cli:
        asyncio.run(_run_cli(config))
        return

    app = create_app(config)
    url = f"http://{config.host}:{config.port}"
    _print_banner(config, mode="HUD Server", url=url)

    if not args.no_browser and config.host in ("127.0.0.1", "localhost"):
        try:
            webbrowser.open(url)
        except Exception:
            pass

    uvicorn.run(app, host=config.host, port=config.port, log_level="warning", ws="websockets-sansio")
