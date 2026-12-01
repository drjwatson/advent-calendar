# The Merry Little Countdown

A family advent calendar covering December 1–25, 2026. Start with December 1, then lock in each plan to unlock the next door. There is no date-based wait; the calendar highlights the current date during those 25 days using your browser’s local time.

## Run with Docker

From this project directory:

```sh
docker compose up --build -d
```

Open `http://localhost:8765` in your browser. The app listens only on the host’s loopback interface. To choose another port, set `ADVENT_PORT` in your shell or in a local `.env` file (for example, `ADVENT_PORT=8766`).

Stop the app with `docker compose down`. The Docker volume keeps your progress across stops, restarts, and rebuilds. **`docker compose down -v` deletes all opened doors and locked plans.**

No accounts, secrets, or internet access are needed to run the calendar with its default `ADVENT_STORAGE=json`. To test hosted storage locally, set `ADVENT_STORAGE=supabase` and the credentials below in your shell or Compose `.env` (see `.env.example`). This uses the same shared progress as any deployment pointing at that Supabase project. Switch back to `json` for your original local save. The two stores do not sync.

## Deploy to Vercel with Supabase

1. Create a dedicated Supabase project with its Data API enabled, then run `supabase/schema.sql` in the SQL Editor. The script initializes one shared calendar without resetting an existing one.
2. Import the repository into Vercel. Use the repository root and leave custom build and output settings unset. `pyproject.toml` declares the Python WSGI entry point; Vercel does not need the Dockerfile or a volume.
3. Set these environment variables in Vercel before deploying. For previews, use a different Supabase project so testing cannot modify the family's live save.

   | Variable | Value |
   | --- | --- |
   | `ADVENT_STORAGE` | `supabase` |
   | `SUPABASE_URL` | Your project's HTTPS URL, such as `https://your-project.supabase.co` |
   | `SUPABASE_SECRET_KEY` | The project's server-side `sb_secret_…` key (not a publishable key) |
   | `ADVENT_PASSWORD` | A non-empty password. A unique, randomly generated password is recommended; `openssl rand -hex 24` is one option. |

4. Deploy and open the HTTPS URL. Sign in with username `family` and `ADVENT_PASSWORD`. This is one shared login; family members don't need Supabase accounts. Keep both secrets server-side and out of source control. The hosted app refuses to serve requests if its storage or password configuration is missing. If using Vercel's own deployment protection too, it is an additional sign-in layer.

All devices on the hosted site share one save. Database writes check the saved revision so concurrent requests cannot silently overwrite one another. Redeploys using the same Supabase project keep that save.

### Copy existing local progress (optional)

Do this after running the schema, **before anyone plays on the hosted copy**. If the local container is running in JSON mode, take a backup without removing the volume:

```sh
mkdir -p data
docker compose cp advent:/data/progress.json ./data/progress-backup.json
```

The `data/` directory is ignored by Git and deployment. In the Supabase SQL Editor, replace `{}` below with the exact JSON object from that saved file, not the output of `/api/days`. If the file does not exist, there is no save to migrate.

```sql
update public.advent_progress
set state = $advent${}$advent$::jsonb, revision = revision + 1
where id = 1 and revision = 0 and state = '{}'::jsonb
returning revision;
```

One returned row means the import succeeded. No returned rows means the cloud calendar is already in use (or the schema wasn't initialized); don't remove the guard to force an overwrite. Verify the hosted doors match the local app before sharing the URL. The local save stays intact.

## Play

1. Pick the next available door, then choose a time range (up to 30, 31–60, or 61–120 minutes), budget, and energy. Cards must match all three choices. Budget levels are relative; no prices are assumed. If no cards match, change your choices before previewing.
2. Preview the winter clue, estimated time, energy, budget, and whether supplies are needed. The door stays sealed, and you can return to the saved preview later.
3. Reroll up to three times from the remaining matching cards or lock in the plan. Rerolls won’t show the same activity twice on a given day. The app prefers activities that aren’t currently showing on another door, but small pools can make repeats across days necessary.
4. Lock it in to punch out the perforated cardboard door and reveal the activity title, instructions, and exact supplies. The animation is skipped when reduced motion is enabled. The grown-up mission and Callie’s mission stay folded until someone opens them.
5. Read only your own mission, then close the card. Slip your goofy word, voice, or mannerism into the activity without announcing it. At the end, guess each other’s tells before comparing missions. On outings, keep the antics between family members.

There are 100 activities in `activities.json`, designed for a teen and parents, with optional ways for a younger sibling to join. Most are free or use everyday supplies. Medium and high budgets also include store challenges and event ideas; check travel time, availability, and the total cost before heading out. To change the deck, edit that file and rebuild. Saved doors reference activity IDs, so editing a card also changes what existing doors assigned to that ID display. Docker saves progress as `progress.json` inside the `advent-progress` volume, not in Git. Use one running server per data volume.

### Browse the activity catalog

Open `/test` on the same site (for example, `http://localhost:8765/test` with Docker). Sort the full deck by title, duration, energy, budget, or whether supplies are needed, in either direction. Expand any activity to view its clue, instructions, supplies, and missions. This page contains spoilers but does not change saved progress. It uses the same sign-in as the calendar when a password is configured.

## Run and test without Docker

Requires Python 3.10 or newer. No dependencies to install.

```sh
PORT=8765 python3 app.py
python3 -m unittest discover -s tests -v
```

When run directly in JSON mode, progress is stored in the project’s ignored `data/` directory unless you set `ADVENT_DATA_DIR`. For Supabase mode outside Docker, export the environment variables shown above; `python3 app.py` doesn't read `.env` automatically.

## GitHub

Create an empty **private** repository named `advent-calendar` in your `drjwatson` account. Verify that `git remote -v` points to it, then run `git push -u origin main` when you’re ready. The family names are in the app, so keep the repository private if you want those details to stay private.