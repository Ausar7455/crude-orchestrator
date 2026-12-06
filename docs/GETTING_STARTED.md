# Getting started (no Python experience needed)

Analogy: this repository is a kitchen. The recipes are in agents/ (what each
cook does), the order slips are in contracts/ (what every dish must include),
and core/ holds the scales and thermometers (the measurements nobody guesses).

## 1. Open it in Cursor
1. Install Cursor and sign in.
2. File > Clone Repository > paste this repository's GitHub URL.
3. Open the chat and say: "Read AGENTS.md and README.md, then explain this
   project to me in plain language."

## 2. Run the tests (proves the measurements work)
In Cursor's terminal (View > Terminal), type one line at a time:
```
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q
```
You should see "9 passed". If not, paste the error into the Cursor chat.

## 3. What to ask Cursor to build next (in order)
1. "Following AGENTS.md, write tests then code for steward/eia.py that fetches
   weekly US crude stocks from the EIA API and writes evidence records that
   pass contracts/evidence_record.schema.json."
2. Same for steward/cftc.py (CFTC disaggregated COT for crude oil).
3. "Write store/ as an append-only SQLite store for evidence, events and forecasts."
4. "Wire agents/01-06 into one weekly run using the Anthropic Python SDK."

Ask for one step at a time and read the explanation in each pull request.

## 4. Laptop or cloud
Start on the laptop. Move to a small cloud server (for example Hostinger KVM 1)
only when you want runs to happen on schedule while the laptop is off.
