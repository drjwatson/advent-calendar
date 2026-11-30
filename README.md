# The Merry Little Countdown

A local family advent calendar covering December 1–25, 2026. Start with December 1, then lock in each plan to unlock the next door. There is no date-based wait; the calendar highlights the current date during those 25 days using your browser’s local time.

## Run with Docker

From this project directory:

```sh
docker compose up --build -d
```

Open `http://localhost:8765` in your browser. The app listens only on the host’s loopback interface. To choose another port, set `ADVENT_PORT` in your shell or in a local `.env` file (for example, `ADVENT_PORT=8766`).

Stop the app with `docker compose down`. The Docker volume keeps your progress across stops, restarts, and rebuilds. **`docker compose down -v` deletes all opened doors and locked plans.**

## Play

1. Pick the next available door, then choose a time range (up to 30, 31–60, or 61–120 minutes), budget, and energy. Cards must match all three choices. Budget levels are relative; no prices are assumed. If no cards match, change your choices before previewing.
2. Preview the winter clue, estimated time, energy, budget, and whether supplies are needed. The door stays sealed, and you can return to the saved preview later.
3. Reroll up to three times from the remaining matching cards or lock in the plan. Rerolls won’t show the same activity twice on a given day. The app prefers activities that aren’t currently showing on another door, but small pools can make repeats across days necessary.
4. Lock it in to punch out the perforated cardboard door and reveal the activity title, instructions, and exact supplies. The animation is skipped when reduced motion is enabled. The grown-up mission and Callie’s mission stay folded until someone opens them.
5. Read only your own mission, then close the card. Slip your goofy word, voice, or mannerism into the activity without announcing it. At the end, guess each other’s tells before comparing missions. On outings, keep the antics between family members.

There are 100 activities in `activities.json`, designed for a teen and parents, with optional ways for a younger sibling to join. Most are free or use everyday supplies. Medium and high budgets also include store challenges and event ideas; check travel time, availability, and the total cost before heading out. To change the deck, edit that file and rebuild. Saved doors reference activity IDs, so editing a card also changes what existing doors assigned to that ID display. Docker saves progress as `progress.json` inside the `advent-progress` volume, not in Git. Use one running server per data volume.

## Run and test without Docker

Requires Python 3.10 or newer. No dependencies to install.

```sh
PORT=8765 python3 app.py
python3 -m unittest discover -s tests -v
```

When run directly, progress is stored in the project’s ignored `data/` directory unless you set `ADVENT_DATA_DIR`.

## GitHub

Create an empty **private** repository named `advent-calendar` in your `drjwatson` account. Verify that `git remote -v` points to it, then run `git push -u origin main` when you’re ready. The family names are in the app, so keep the repository private if you want those details to stay private.