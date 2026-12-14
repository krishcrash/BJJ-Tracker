# BJJ Tracker

A self-hosted, phone-first app for logging BJJ training: what you drilled, what happened in sparring, sticking points, your game, your current focus and questions for your coach. It then shows where you're doing well, where you're stuck and what to work on next.

- One Docker container, with SQLite in a mounted folder (`./data`).
- No login of its own. It's reachable on your home network at `http://<server-ip>:8090`, and from outside only through **Cloudflare Access**. Don't port-forward it on your router.
- No AI features, and nothing leaves your server.

---

## Testing locally (on your laptop)

Nothing here is live. Pick whichever is easiest.

### A. Docker, exactly as on the server

```bash
docker compose up -d --build
open http://localhost:8090        # or just visit it in your browser
docker compose logs -f            # watch the logs (Ctrl-C to stop watching)
docker compose down               # stop it (your data stays in ./data)
```

### B. Without Docker (quickest for poking at the code)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
BJJ_DATA_DIR=./data-dev .venv/bin/uvicorn app.main:app --reload
# open http://localhost:8000
```

### Try it on your phone over home Wi-Fi

Once it's running, open `http://<your-laptop-ip>:8090` on the phone (find the IP with `ip -4 addr`).

### Demo data (to see the dashboard with something in it)

This fills a **separate** database with about 3 months of made-up sessions. It refuses to touch a database that already has sessions in it.

```bash
# without Docker
.venv/bin/python -m app.demo --data-dir ./data-demo
BJJ_DATA_DIR=./data-demo .venv/bin/uvicorn app.main:app --port 8001
# open http://localhost:8001, and delete ./data-demo when you're done
```

### Automated tests

```bash
.venv/bin/pytest                 # unit + HTTP tests (about 2 seconds)
scripts/persistence_test.sh      # Docker: data survives restart/rebuild, backup restores
```

`persistence_test.sh` uses its own throwaway folder, port (18080) and compose project, so it never touches `./data`.

---

## Deploying to the server (Ubuntu + Docker)

```bash
git clone https://github.com/krishcrash/BJJ-Tracker.git
cd BJJ-Tracker
docker compose up -d --build
curl -s http://127.0.0.1:8090/health      # -> {"ok":true}
```

The database is created in `./data/bjj.sqlite3` on first start, along with the starter move list.

**Time zone:** dates use `TZ` (default `Europe/London`). To change it, create a `.env` file next to `compose.yaml`:

```
TZ=Europe/London
# BJJ_PORT=8090      # host port if 8090 is taken
# BJJ_BIND=127.0.0.1 # only reachable from the server itself (default: the whole home network)
```

### Cloudflare tunnel and Access

In Cloudflare Zero Trust → Networks → Tunnels → your tunnel → **Public hostname**:

- **Subdomain/domain:** e.g. `bjj.yourdomain.com`
- **Service:** `HTTP` → `localhost:8090` if `cloudflared` is installed on the server itself, or `<server-ip>:8090` (e.g. `192.168.1.150:8090`) if `cloudflared` runs in its own Docker container, like any other container.

Alternatively, with `cloudflared` in Docker, you can put both containers on one Docker network and use `http://bjj:8000` as the service:

```yaml
# compose.override.yaml (next to compose.yaml)
services:
  bjj:
    networks: [tunnel]
networks:
  tunnel:
    external: true
    name: <the network your cloudflared container is on>
```

Then in Zero Trust → Access → **Applications**, add a self-hosted application for `bjj.yourdomain.com` with a policy that allows only your email. **Don't expose the port any other way**, because the app trusts whoever reaches it.

**Add to home screen:** open the site on your phone and use "Add to Home Screen" for one-tap logging.

---

## Updating

```bash
cd BJJ-Tracker
scripts/backup.sh               # optional but sensible
git pull
docker compose up -d --build
```

Database changes are applied automatically at start-up and never touch your data. Your edits to the move list are never overwritten.

---

## Backups

Everything is in `./data/bjj.sqlite3`. Back it up while the app is running (safe; uses SQLite's online backup):

```bash
scripts/backup.sh                       # -> data/backups/bjj-<timestamp>.sqlite3 (keeps newest 30)
scripts/backup.sh /mnt/nas/bjj-backups  # ...and copies the new one somewhere else too
```

**Nightly**, via `crontab -e` on the server:

```
15 3 * * *  cd /home/<you>/BJJ-Tracker && scripts/backup.sh /path/off/this/disk >> data/backups/backup.log 2>&1
```

Backups on the same disk don't survive a dead disk. Copy them somewhere else too (NAS, USB, `rclone` to cloud storage, or just `scp` one to your laptop now and then):

```bash
scp server:BJJ-Tracker/data/backups/bjj-*.sqlite3 ~/bjj-backups/
```

### Restore

```bash
docker compose down
cp data/bjj.sqlite3 data/bjj.sqlite3.before-restore     # keep the current one, just in case
rm -f data/bjj.sqlite3-wal data/bjj.sqlite3-shm
cp data/backups/bjj-20261214-031500.sqlite3 data/bjj.sqlite3
docker compose up -d
```

### Export

**More → Export CSV** downloads a ZIP of CSV files (sessions, items, injuries, sticking points and their history, focus history and checks, coach questions, moves and links). It's a readable copy for spreadsheets. For restoring, use the backups above.

---

### Import from a spreadsheet

**More › Import** takes a CSV (Google Sheets: File › Download › CSV; Excel: Save As › CSV UTF-8).
You match each column to a field, check a preview, link any move names the app doesn't know, then import.
Rows with no date join the session above; rows on the same date become one session. Dates you've already
logged are skipped, so importing the same file twice is safe, and **Undo this import** removes the last import.
Take a backup first if you're importing a lot.

## How things work (short version)

- **Logging:** both parts (drilled, sparring) are optional. A move name is never required: describe it in your own words and link it later from **More → Untagged items**. Drafts are kept on your phone until you save.
- **Sticking points:** anything marked struggled or went poorly, or noted under "struggled with" (even on something that went well), becomes a sticking point. If the move already has an open one, you choose "same issue" or "new". Status changes (struggling / improving / solved) are kept as history.
- **My game:** star positions, moves and "leads to" links. **Moves → My game** shows only those, plus the steps connecting them. Stars never change history or ratings.
- **Dashboard:** every number shows how much data it rests on. Under 3 rated items means "not enough data". Untagged and unrated items are counted separately. The "work on next" scoring is listed in full at the bottom of the dashboard.

## Project layout

```
app/main.py            FastAPI app          app/analysis.py   all the stats and scoring
app/db.py              SQLite + migrations  app/mygame.py     "My game" view logic
app/repo.py            write logic          app/backup.py     backups      app/demo.py  demo data
app/routes/            pages and API        app/templates/    HTML         app/static/  CSS + JS
app/migrations/        schema (SQL)         app/seed/moves.yaml  starter move list (loaded once)
tests/                 pytest               scripts/          backup + persistence test
```
