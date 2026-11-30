# Rehab YouTube preparation

Today now resolves approved exercise media for its current rehab blocks through the existing exercise_media service and ExerciseMediaProvider. The canonical rehab drill ID is the video identity; wording changes never select another movement. Media remains presentation metadata outside the prescription revision and frozen snapshot. Missing/unavailable clips leave the prescribed cues usable.

`rehab-video-curation.csv` contains 134 distinct published physical rehab identities after PR #3444, with their exact prescription instructions. The 121 existing unreviewed URLs are in `suggested_url`; 13 rows need candidate discovery. The `youtube_url`, `start_s` and `end_s` approval fields remain blank until reviewed. No clinical data, schema or player changes are needed.

## Curation workflow

1. Find a clip matching the exact movement, support, range and resistance in review_context. Keep aliases empty unless identical mechanics are established; a shared family/name is insufficient.
2. Run the existing resumable Gemini reviewer against the rehab CSV. Start with a five-row pilot and use the same output path when resuming.

   ```powershell
   python tools/exercise_media.py review docs/rehab-video-curation.csv --out rehab-reviewed.csv --limit 5 --max-candidates 3
   python tools/exercise_media.py review-status rehab-reviewed.csv
   # After checking pilot quality, resume all remaining rows:
   python tools/exercise_media.py review docs/rehab-video-curation.csv --out rehab-reviewed.csv --max-candidates 3
   ```

   Use the configured Gemini and search credentials. The review skims the first 30 seconds for a recognisable movement match and a complete rep or hold, rejecting obvious differences in setup or loading. The existing candidate budget is three videos total: try the supplied URL first and search up to two replacements if it fails. No clinical analysis is requested. Gemini writes suggestions and `ai_start_s` / `ai_end_s`, never approval fields. A person must inspect the selected clip, approve its exact movement and segment, and copy `suggested_url`, `ai_start_s` and `ai_end_s` into `youtube_url`, `start_s` and `end_s` respectively. Leave rejected or unresolved rows blank. Use a fresh checkpoint if the canonical prescription changes.
3. With existing service credentials configured, run tools/exercise_media.py import rehab-reviewed.csv --dry-run, inspect results, then import approved rows through the existing tool. It checks availability, embedding, age restrictions and loop bounds. Never commit credentials.
4. Verify clips in Today using the existing thumbnail/YouTube nocookie player. The usual media availability sweep handles unavailable videos.

### Attach a reviewed URL to an existing bank exercise

Find the exercise's `rehab_drill_id` in today's live prescription or its `id`
in `data/rehab_bank.json`. Use the corresponding **exact** `exercise_key` row in
`docs/rehab-video-curation.csv`. For example, bank ID
`chest_strain_comfortable_movement` uses media key
`chest-strain-comfortable-movement`. Do not edit the bank or its clinical hashes.

Fill that row's `youtube_url` with the reviewed watch URL
(`https://www.youtube.com/watch?v=<11-character-video-id>`), short link
(`https://youtu.be/<11-character-video-id>`) or Shorts URL
(`https://www.youtube.com/shorts/<11-character-video-id>`). Required whole-second `start_s`
and `end_s` identify the reviewed demonstration segment (0 <= start_s < end_s <= 30). Keep the other identity and
review context columns intact, and leave `aliases` empty for a rehab-specific
movement.

```powershell
python tools/exercise_media.py import docs/rehab-video-curation.csv --dry-run
python tools/exercise_media.py import docs/rehab-video-curation.csv
```

The existing importer validates the video and saves its parsed `video_id` and
segment in `public.exercise_media`; no schema change or bank activation is
required. Use the existing backend service credentials and YouTube Data API key
in your local environment. Credentials belong outside the CSV and repository.
The serving index caches media for up to five minutes. Refresh Today after it
expires to see the clip on existing plans without regeneration.

Missing or invalid media leaves the exercise instructions and prescription
usable. The shared player's embedding-error state offers **Watch on YouTube**
and retains the instructions below it. A demo never changes the exercise's
approved range, resistance, restrictions, dose or completion/progression result.

## First LOAD clips to review

- Achilles: floor-level controlled lowering, bodyweight, stable support. Despite the historical drill ID containing `on_step`, the approved prescription is floor-level only. Reject step/drop, excessive dorsiflexion and weighted demonstrations.
- Lateral elbow: palm-down table-supported forearm, empty hand, comfortable wrist range within clinician restrictions, slow five-second lowering. Reject dumbbells, bands, forceful grip and forced end range.
- Ankle sprain: chair-seated bilateral heel raise and slow lowering on the floor. Reject standing, step, weights, bands, knee pressure and forced range. Keep the prescribed once-daily 1 × 10 cap.

A video illustrates mechanics; it cannot expand permission, dose, exercise selection or clinical eligibility. These LOAD clips remain pending human review; no video is approved by this PR.
