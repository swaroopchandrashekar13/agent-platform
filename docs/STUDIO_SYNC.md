# The YouTube studio on the portal

The four-channel dashboard (The Unseen Years, Hard Light, Fortune and Folly and
Fatal Flaws) is made by the studio in `yt-automation`, which runs on the laptop.
The portal shows it on the **YouTube channels** page, behind the portal's own
sign-in.

## How the two talk

The laptop calls the portal. The portal never calls the laptop.

```
laptop studio ──HTTPS POST /api/studio/sync (sync key)──▶ portal
              ◀── ticks waiting to be applied ──────────
```

- About once a minute the studio sends `POST /api/studio/sync` with
  `Authorization: Bearer tfs_…`. It sends the dashboard only when it changed,
  plus the results of any ticks it applied.
- The portal keeps the latest dashboard per account and replies with the
  *Mark as uploaded* and *undo* ticks waiting for the studio.
- The studio applies each tick to its own `hand_uploads` store and reports back
  on the next call, so the portal can show it as done or show why it failed.
- No port is opened on the laptop and nothing needs a tunnel or a DNS change.
  When the laptop is off, the page shows the last dashboard with a warning, and
  ticks wait until it is back.

## What the portal keeps

- `studio_links`: one row per account with the SHA-256 of the sync key (the key
  itself is shown once, when it is made), the last dashboard and when it came.
- `studio_ticks`: ticks made on the page, waiting, applied, failed or cancelled.
  The last 50 finished ones are kept.

The dashboard is cleaned before it is stored (`app/studio/snapshot.py`): only
known fields are kept, local file paths and the Creator OS address are dropped,
lengths are capped, and YouTube links are rebuilt from the video ids, so the
page only ever links to `www.youtube.com` and `studio.youtube.com`.

Only the studio's own videos and Fatal Flaws runs can be ticked (keys `q…`,
`p…` and `ff-…`). A Fatal Flaws tick is stored in the studio only; nothing is
ever written to Creator OS.

## Connecting the studio

1. Sign in to the portal and open **YouTube channels**.
2. Press **Make a sync key** and copy the two lines it shows.
3. Add them to the studio's `studio.env` on the laptop:

   ```
   PORTAL_URL=https://portal.swaroopchand.in
   PORTAL_SYNC_KEY=tfs_…
   ```

4. Restart the studio. The page fills in within a minute.

Making a new key stops the old one at once. **Disconnect** removes the key, the
stored dashboard and any waiting ticks.
