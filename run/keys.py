"""See which API keys are close to their end date, and renew them.

    .venv\\Scripts\\python -m run.keys                    list the keys (never their values)
    .venv\\Scripts\\python -m run.keys renew              renew whatever is due, asking first
    .venv\\Scripts\\python -m run.keys renew EIA_API_KEY  renew one key now
    .venv\\Scripts\\python -m run.keys --watch            silent unless something is due (daily task)

No provider here hands out a new key to a program, so for a key this opens the
provider's page and you paste the new one into a hidden prompt. Claude is the
exception: with CLAUDE_AUTH=signin in .env there is no key, and renewing means
approving a sign-in in your browser.

Values are never printed. The only network call is the free Claude check, which
goes through core/llm.py. Your browser and Anthropic's `ant` tool do the rest.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from datetime import date
from pathlib import Path

from core.llm import check_access, uses_sign_in
from run.main import ROOT, load_env_file

ENV_PATH = ROOT / ".env"
WARN_DAYS = 21
DUE = 3  # exit code when something needs renewing
CLAUDE = "ANTHROPIC_API_KEY"

# Where each key comes from. Change a link here if a site moves it.
PAGES = {
    CLAUDE: "https://platform.claude.com/keys/api-keys",
    "EIA_API_KEY": "https://www.eia.gov/opendata/register.php",
    "MASSIVE_API_KEY": "https://massive.com/dashboard",
    "FRED_API_KEY": "https://fredaccount.stlouisfed.org/apikeys",
    "USDA_API_KEY": "https://apps.fas.usda.gov/opendatawebv2/",
}
CLAUDE_PROBLEMS = {
    "refused": "Claude refused it: it has expired or was turned off",
    "missing": "not set up",
}


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    load_env_file(path, values)
    return values


def set_outside(values: dict[str, str], environ) -> set[str]:
    """Settings Windows (or the terminal) already holds with a different value.

    Those win over .env in every run, so changing .env would have no effect.
    """
    return {name for name in [*PAGES, "CLAUDE_AUTH"]
            if name in environ and environ[name].strip() != values.get(name, "").strip()}


def end_date(values: dict[str, str], name: str) -> date | None:
    """The date typed as NAME_EXPIRES. Raises ValueError when it is not a date."""
    text = values.get(f"{name}_EXPIRES", "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name}_EXPIRES in .env is not a date like 2027-04-05") from None


def problems(values: dict[str, str], today: date, claude: str) -> dict[str, str]:
    """What needs renewing, by key name. `claude` is the answer from check_access."""
    found: dict[str, str] = {}
    for name in PAGES:
        if name == CLAUDE and uses_sign_in(values):
            continue  # a sign-in has no end date to read; the check below covers it
        if not values.get(name, "").strip():
            continue
        try:
            ends = end_date(values, name)
        except ValueError as exc:
            found[name] = str(exc)
            continue
        if ends is None:
            continue
        left = (ends - today).days
        if left < 0:
            found[name] = f"expired on {ends}"
        elif left <= WARN_DAYS:
            found[name] = f"expires on {ends} ({left} days left)"
    if claude in CLAUDE_PROBLEMS:
        found[CLAUDE] = CLAUDE_PROBLEMS[claude]
    return found


def set_values(path: Path, changes: dict[str, str]) -> None:
    """Change or add NAME=value lines in .env, leaving every other line as it was.

    The new file replaces the old one in a single step, so a crash cannot leave
    half a file.
    """
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    left = dict(changes)
    out = []
    for line in lines:
        match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        name = match.group(1) if match else None
        if name in changes:
            if name in left:
                out.append(f"{name}={left.pop(name)}")
            continue  # drop repeats: the first line wins when .env is read
        out.append(line)
    out += [f"{name}={value}" for name, value in left.items()]
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".env.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def renew_sign_in(*, check=check_access, run=subprocess.run, which=shutil.which) -> bool:
    """Open Anthropic's sign-in in the browser. The owner approves there."""
    tool = which("ant")
    if not tool:
        print("Anthropic's `ant` tool is not installed. See docs/KEYS.md.")
        return False
    # A key left in the environment would hide the sign-in from the tool.
    env = {k: v for k, v in os.environ.items() if k not in (CLAUDE, "ANTHROPIC_AUTH_TOKEN")}
    print("Your browser is opening. Approve the sign-in there.")
    # Checked first: an older sign-in may still work after a cancelled one.
    if run([tool, "auth", "login"], env=env).returncode != 0:
        print("The sign-in did not finish. Nothing changed; try again.")
        return False
    if check() == "ok":
        print("Done: Claude accepted the new sign-in.")
        return True
    print("Claude has not accepted the sign-in yet. Nothing else changed; try again.")
    return False


def renew_key(name: str, path: Path, today: date, *, check=check_access, ask=input,
              secret=getpass.getpass, browse=webbrowser.open) -> bool:
    """Swap one key in .env. The old key stays until the new one is accepted."""
    print(f"Opening {PAGES[name]}")
    print("Create a new key there and save it in Bitwarden first.")
    browse(PAGES[name])
    new = secret("Paste the new key here (it stays hidden), or press Enter to stop: ").strip()
    if not new:
        print("Stopped. Your old key is unchanged.")
        return False
    if re.search(r"\s", new) or "=" in new:
        print("That does not look like a key. Your old key is unchanged.")
        return False
    if name == CLAUDE:
        answer = check(api_key=new)
        if answer != "ok":
            print(f"Claude did not accept the new key ({answer}). Your old key is unchanged.")
            return False
    ends = ask("End date shown on the page, like 2027-04-05 (Enter if it has none): ").strip()
    while ends:
        try:
            if date.fromisoformat(ends) >= today:
                break
            print("That date has already passed.")
        except ValueError:
            print("Please type it as year-month-day.")
        ends = ask("End date (Enter if it has none): ").strip()
    set_values(path, {name: new, f"{name}_EXPIRES": ends})
    print(f"Saved the new {name} in .env.")
    if name == CLAUDE:
        print("Claude accepted it. Now disable the old key on that page, and delete it in a few days.")
    else:
        print("Test it with: python -m run --dry-run (EIA and Massive). Then retire the old key.")
    return True


def report(values: dict[str, str], due: dict[str, str], claude: str) -> str:
    lines = []
    for name in PAGES:
        if name == CLAUDE and uses_sign_in(values):
            state = due.get(name) or f"browser sign-in, check: {claude}"
        elif name in due:
            state = due[name]
        elif not values.get(name, "").strip():
            state = "not set"
        else:
            ends = end_date(values, name)
            state = f"set, ends {ends}" if ends else "set, no end date recorded"
            if name == CLAUDE:
                state += f", check: {claude}"
        lines.append(f"{'!' if name in due else ' '} {name}: {state}")
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, env_path: Path = ENV_PATH, today: date | None = None,
         check=check_access, ask=input, sign_in=renew_sign_in, swap=renew_key) -> int:
    parser = argparse.ArgumentParser(description="List API keys and renew the ones that are due.")
    parser.add_argument("action", nargs="?", choices=["list", "renew"], default="list")
    parser.add_argument("name", nargs="?", choices=list(PAGES), help="Renew this key even if it is not due.")
    parser.add_argument("--watch", action="store_true", help="Print nothing; exit code 3 if something is due.")
    args = parser.parse_args(argv)
    now = today or date.today()

    values = read_env(env_path)
    outside = set_outside(values, os.environ)
    # Describe what a run would really use, which is also what check() tests.
    values.update({name: os.environ[name] for name in outside})
    if uses_sign_in(values):
        outside.discard(CLAUDE)  # no key is used, so a leftover one changes nothing
    for name in outside:
        values.pop(f"{name}_EXPIRES", None)  # that date belongs to the key in .env
    load_env_file(env_path, os.environ)  # check_access reads the environment
    claude = check()
    due = problems(values, now, claude)
    if args.watch:
        return DUE if due else 0
    print(report(values, due, claude))
    for name in sorted(outside):
        print(f"{name} is also set outside .env, and that value wins. Remove it from your "
              "Windows environment variables, then open a new terminal.")
    if args.action == "list":
        return DUE if due else 0

    targets = [args.name] if args.name else list(due)
    if not targets:
        print("Nothing needs renewing.")
        return 0
    done = True
    for name in targets:
        print()
        if name in outside:
            print(f"{name} was not renewed: remove the value set outside .env first.")
            done = False
        elif ask(f"Renew {name} now? [y/N] ").strip().lower() != "y":
            print("Left as it is.")
            done = False
        elif name == CLAUDE and uses_sign_in(values):
            done = sign_in() and done
        else:
            done = swap(name, env_path, now) and done
    return 0 if done else DUE


if __name__ == "__main__":
    sys.exit(main())
