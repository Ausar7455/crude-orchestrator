# Looking after your API keys

Analogy: a key is a hotel key card. When it runs out, the desk issues a new
card; it cannot recharge the old one. So the job is to get the new card before
the old one stops.

## See where you stand
```
python -m run.keys
```
It lists each key, whether it is set, and its end date. It never prints a key.
Claude's key is also tested, for free.

The end dates come from your `.env`. When a page shows one, record it:
```
ANTHROPIC_API_KEY_EXPIRES=2027-01-05
```

## Replace a key
```
python -m run.keys renew                    (whatever is due)
python -m run.keys renew EIA_API_KEY        (one key, any time)
```
It opens the provider's page. You create the key, save it in Bitwarden, and
paste it into a hidden prompt. A new Claude key is tested before it replaces the
old one. Test EIA and Massive afterwards with `python -m run --dry-run`.
Then turn the old key off on the provider's page.

Why paste at all? No provider here documents a way for a program to be handed a
new key. For Claude this is stated: its management API lists keys but never
returns the secret.

## Be asked on the laptop, once a day (optional)
```
powershell -ExecutionPolicy Bypass -File scripts\install_key_check.ps1
```
A window opens only when a key ends within three weeks or Claude refuses it.

## Claude with no key at all (optional)
Instead of a key you can sign in through your browser. Renewing is then one
approval, every few weeks. It suits your own laptop, not a server.
1. Download the Windows zip of Anthropic's `ant` tool from
   https://github.com/anthropics/anthropic-cli/releases and put `ant.exe` in a
   folder on your PATH.
2. Run `ant auth login` and approve in the browser.
3. In `.env`, set `CLAUDE_AUTH=signin`. To go back to the key, clear it.

Usage is billed to the same Claude Console account you pick when signing in.
If Claude Code says its own `/login` is expiring or has ended, run `/login`
first, or it can switch to this sign-in without asking and bill that account.

`ant` connects to Anthropic itself, outside core/gateway.py, and only when you
answer y. The research calls still go through core/llm.py.
