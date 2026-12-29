"""CLI entrypoint for launching the Jarvis HUD server or interactive terminal mode."""

from __future__ import annotations

import argparse
import asyncio
import threading
import webbrowser
from typing import Sequence

import uvicorn
from rich.console import Console
from rich.markup import escape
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


def _render_cli_event(evt: dict) -> dict | None:
    """Render a streaming event to the terminal and return any confirmation prompt event."""
    etype = evt.get("type")
    if etype == "TEXT_BLOCK_DELTA":
        console.print(evt.get("delta", ""), end="", markup=False)
    elif etype == "TOOL_CALL_START":
        tool_name = escape(str(evt.get("tool_call_name", "")))
        console.print(f"\n  [dim cyan]\\[tool: {tool_name}][/dim cyan]", end="")
    elif etype == "REQUIRE_USER_CONFIRM":
        return evt
    elif etype == "ERROR":
        err_msg = escape(str(evt.get("message", "")))
        console.print(f"\n  [red]{err_msg}[/red]", end="")
    return None


async def _run_cli(config: JarvisConfig) -> None:
    agent = JarvisAgent(config)
    _print_banner(config, mode="Interactive Terminal")
    console.print("[dim]Type a command (or 'exit' / 'quit' to close).[/dim]\n")

    shutting_down = False
    while not shutting_down:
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
            confirm_evt = _render_cli_event(evt)
            if confirm_evt is not None:
                pending_confirm = confirm_evt
        console.print()

        while pending_confirm:
            tcs = pending_confirm.get("tool_calls", [])
            names = ", ".join(str(t.get("name", "?")) for t in tcs)
            try:
                ans = await asyncio.to_thread(
                    console.input,
                    f"[bold yellow]Approve {escape(names)}? \\[y/N]: [/bold yellow]",
                )
            except (EOFError, KeyboardInterrupt):
                console.print("\n[dim]Shutting down Jarvis.[/dim]")
                shutting_down = True
                break
            confirmed = ans.strip().lower() in ("y", "yes", "approve")
            decisions = [{"tool_call_id": t["id"], "confirmed": confirmed} for t in tcs]
            next_pending = None
            console.print("[bold cyan]Jarvis › [/bold cyan]", end="")
            async for evt in agent.stream_confirmation(pending_confirm["reply_id"], decisions):
                confirm_evt = _render_cli_event(evt)
                if confirm_evt is not None:
                    next_pending = confirm_evt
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
    url_host = f"[{config.host}]" if ":" in config.host and not config.host.startswith("[") else config.host
    url = f"http://{url_host}:{config.port}"
    _print_banner(config, mode="HUD Server", url=url)

    browser_timer: threading.Timer | None = None
    if not args.no_browser and config.host in ("127.0.0.1", "localhost", "::1"):
        def _open_browser() -> None:
            try:
                webbrowser.open(url)
            except Exception:
                pass

        browser_timer = threading.Timer(0.8, _open_browser)
        browser_timer.daemon = True
        browser_timer.start()

    try:
        uvicorn.run(app, host=config.host, port=config.port, log_level="warning", ws="websockets-sansio")
    finally:
        if browser_timer is not None:
            browser_timer.cancel()
