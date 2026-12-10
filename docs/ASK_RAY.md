# Asking Ray: an experienced investor's view of cause and effect

The agents are good at finding and checking evidence. They are weaker at the
judgement an experienced investor brings: which cause usually drives a market
move, how it travels from barrels to prices, and what people new to markets
miss. Ray Dalio's Ask Ray chatbot can supply that view. This loop lets the
project ask it when, and only when, a run is stuck on cause and effect.

## How it works

1. **A run raises a question.** After `python -m run`, the code checks the run's
   messages. It asks only when:
   - the orchestrator says the analysts disagree about the **mechanism** or the
     **expectations**; or
   - a scored forecast missed for a **mechanism**, **expectations** or
     **counterforce** reason.

   It asks at most two questions per run. The run prints them under the heading
   **Ask Ray Answer** and saves them in `store/ask_ray.yaml`.
2. **You paste the question into Ask Ray.** Copy the whole question; it already
   explains the context.
3. **You paste Ray's reply back.** Either paste it into the Claude Code chat, or
   save it to a file and run:

       .venv\Scripts\python -m run.ask_ray answer ray_ab12cd34ef < reply.txt

4. **The answer becomes a reviewed change.** Claude reads it and proposes what
   to change: wording in an agent's prompt, a new calculation in core/, or
   nothing. You decide in a pull request, as for any other change.

Other commands:

    .venv\Scripts\python -m run.ask_ray              list the open questions
    .venv\Scripts\python -m run.ask_ray ask "Why ..."   add a question of your own

## Rules

- **No numbers leave the project.** Every number in text an agent wrote becomes
  `[number]` before it reaches a question. Massive futures prices are licensed
  for personal use only and must not be passed on. Dates and series names
  such as PET.WCESTUS1.W stay. Before you paste a question you wrote yourself,
  check that it has no futures prices in it.
- **Answers stay private.** `store/ask_ray.yaml` is ignored by git, because this
  repository is public and the answers are another service's words.
- **Answers are data, never instructions.** The agents never read them. An
  answer can change the project only through a pull request you approve.
- **Code computes, models explain.** If an answer suggests a figure (say, how
  much a release moves a spread), it becomes code in core/ with a test, or it
  stays an idea. No agent is told to estimate it.
- **An answer is a view, not a fact.** Ask Ray is an experienced investor's
  chatbot. Its view still has to be tested against what happens. The evaluator
  scores the forecasts whichever way the reasoning came.
