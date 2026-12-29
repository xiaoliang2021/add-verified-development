#!/usr/bin/env python3
"""Run explicitly configured project quality checks without changing the project."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any


class ConfigError(ValueError):
    """Raised when the quality gate configuration is invalid."""


def _require_string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{field} must be a non-empty array of strings")
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ConfigError(f"{field} must contain only non-empty strings")
    return value


def load_config(config_path: Path, root: Path) -> list[dict[str, Any]]:
    try:
        with config_path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"configuration not found: {config_path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"invalid JSON in {config_path}: line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    except OSError as exc:
        raise ConfigError(f"cannot read {config_path}: {exc}") from exc

    if not isinstance(data, dict) or data.get("version") != 1:
        raise ConfigError("configuration must be an object with version set to 1")
    raw_commands = data.get("commands")
    if not isinstance(raw_commands, list) or not raw_commands:
        raise ConfigError("commands must be a non-empty array")

    commands: list[dict[str, Any]] = []
    names: set[str] = set()
    for index, raw in enumerate(raw_commands, start=1):
        prefix = f"commands[{index}]"
        if not isinstance(raw, dict):
            raise ConfigError(f"{prefix} must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{prefix}.name must be a non-empty string")
        if name in names:
            raise ConfigError(f"duplicate command name: {name}")
        names.add(name)
        argv = _require_string_list(raw.get("argv"), f"{prefix}.argv")

        cwd = root
        if "cwd" in raw:
            if not isinstance(raw["cwd"], str) or not raw["cwd"].strip():
                raise ConfigError(f"{prefix}.cwd must be a non-empty string")
            cwd = (root / raw["cwd"]).resolve()
        if not cwd.is_dir():
            raise ConfigError(f"{prefix}.cwd is not an existing directory: {cwd}")

        env: dict[str, str] = {}
        raw_env = raw.get("env", {})
        if not isinstance(raw_env, dict):
            raise ConfigError(f"{prefix}.env must be an object")
        for key, value in raw_env.items():
            if not isinstance(key, str) or not key or not isinstance(value, str):
                raise ConfigError(f"{prefix}.env keys and values must be strings")
            env[key] = value

        timeout = raw.get("timeout_seconds", 300)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ConfigError(f"{prefix}.timeout_seconds must be a positive number")

        commands.append(
            {
                "name": name,
                "argv": argv,
                "cwd": cwd,
                "env": env,
                "timeout": float(timeout),
            }
        )
    return commands


def _display_argv(argv: list[str]) -> str:
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def _print_output(label: str, value: str | bytes | None) -> None:
    if value is None:
        return
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if value:
        print(f"--- {label} ---")
        print(value, end="" if value.endswith("\n") else "\n")


def run_command(command: dict[str, Any]) -> dict[str, Any]:
    name = command["name"]
    argv = command["argv"]
    cwd: Path = command["cwd"]
    executable = shutil.which(argv[0])

    print(f"\n=== {name} ===", flush=True)
    print(f"cwd: {cwd}")
    print(f"command: {_display_argv(argv)}", flush=True)
    if executable is None:
        print(f"ERROR: executable not found on PATH: {argv[0]}", file=sys.stderr)
        return {"name": name, "status": "launch_error", "returncode": None}

    env = os.environ.copy()
    env.update(command["env"])
    started = time.monotonic()
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=command["timeout"],
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        _print_output("stdout before timeout", exc.stdout)
        _print_output("stderr before timeout", exc.stderr)
        print(f"TIMEOUT after {elapsed:.2f}s (limit {command['timeout']:g}s)", file=sys.stderr)
        return {"name": name, "status": "timeout", "returncode": None}
    except OSError as exc:
        print(f"ERROR: could not start process: {exc}", file=sys.stderr)
        return {"name": name, "status": "launch_error", "returncode": None}

    elapsed = time.monotonic() - started
    _print_output("stdout", result.stdout)
    _print_output("stderr", result.stderr)
    status = "passed" if result.returncode == 0 else "failed"
    print(f"result: {status}; exit={result.returncode}; duration={elapsed:.2f}s")
    return {"name": name, "status": status, "returncode": result.returncode}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run quality checks defined in a JSON file; never modify the project."
    )
    parser.add_argument("--config", required=True, type=Path, help="path to quality.json")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project root")
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="NAME",
        help="run only the named check; repeat for multiple checks",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = args.root.expanduser().resolve()
    config_path = args.config.expanduser()
    if not config_path.is_absolute():
        config_path = (Path.cwd() / config_path).resolve()

    try:
        commands = load_config(config_path, root)
        selected = commands
        if args.only:
            requested = list(dict.fromkeys(args.only))
            known = {command["name"] for command in commands}
            missing = [name for name in requested if name not in known]
            if missing:
                raise ConfigError(f"unknown --only name(s): {', '.join(missing)}")
            selected = [command for command in commands if command["name"] in requested]
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 2

    try:
        results = [run_command(command) for command in selected]
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130

    print("\n=== Summary ===")
    for result in results:
        code = "n/a" if result["returncode"] is None else str(result["returncode"])
        print(f"{result['name']}: {result['status']} (exit={code})")
    failures = [result for result in results if result["status"] != "passed"]
    print(f"Total: {len(results)}; passed: {len(results) - len(failures)}; failed: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
