# Browser test for the extension

Plays a 6-minute lesson in Chromium with the extension loaded. It checks that:

- the "Make notes from this video?" card appears by itself,
- Start captures screenshots (cropped to the video) and captions at 3× speed,
- notes are made when the video ends, and the pill offers "Open notes",
- the popup lists the lesson,
- "Never on this site" stops the card.

It makes real Claude calls (one section and an overview).

```bash
# 1. A test lesson made from an existing job (any job with a video file and transcript)
.venv/bin/python tests/extension/make_clip.py jobs/<job-id> /tmp/notesos-site
cd /tmp/notesos-site && python3 -m http.server 8790 --bind 127.0.0.1

# 2. The capture server, in another terminal
.venv/bin/notesos serve -p 8799

# 3. The test, in a folder where `npm i playwright` has been run
CHROME="/path/to/Google Chrome for Testing" node tests/extension/e2e.js   # HEADED=1 to watch
```

Screenshots of each step go to `$SHOTS` (default: a `notesos-e2e-shots` folder in the system temp directory). Afterwards, delete the test lesson's `jobs/cap-*` folder and its notes.

## Asking before notes are made

`confirm.js` checks the question about cost and time: on the lesson page, after the page is closed, **Make all** in the popup, the second click when the price isn't known, **Not now** to a remake, and refusing a server that is too old to ask. It starts its own server with a made-up AI, so it costs nothing and needs no other terminal.

```bash
CHROME="/path/to/Google Chrome for Testing" node tests/extension/confirm.js
```

## Course sites (simulated)

`sites.js` loads simulated Coursera, DeepLearning.AI and Udemy lesson pages (in `sites/`) at their real addresses inside the test browser. Nothing goes to the real sites. Each page tests a different case:

| Page | Video | Captions |
|---|---|---|
| Coursera | plain `<video>` | caption file fetched by the page's own script (no `<track>`) |
| DeepLearning.AI | inside a player's shadow DOM, like `<mux-player>` | `<track>`s pointing at HLS playlists, a player that turns tracks back off, a Spanish file and a thumbnail-sprite `.vtt` that must be ignored |
| Udemy | inside a same-origin iframe | caption file from a CDN address |

It checks the course name, lesson title, site, that all 26 caption lines arrived, and that screenshots were taken. It stops before notes are made (no Claude calls) and deletes its test lessons.

```bash
.venv/bin/notesos serve -p 8799        # in another terminal
SITE_DIR=/tmp/notesos-site CHROME="/path/to/Google Chrome for Testing" node tests/extension/sites.js
```

These pages imitate the sites' structure. They don't prove the real pages still look like this, so check one real lesson on each site after changes.

## YouTube (simulated)

`youtube.js` loads a simulated YouTube watch page (`sites/youtube.html`) at a real youtube.com address. YouTube's player draws captions itself and only downloads them, as `/api/timedtext` in its own json3 format, when CC is on. The page plays a 5-second ad with captions of its own first. The test checks that the extension waits for the ad, switches CC on just long enough for the player to fetch the captions, reads all 26 lines, ignores the ad's captions, switches CC back off, records no sound, and drops `&t=12s` from the lesson address. No Claude calls; it deletes its test lesson.

```bash
.venv/bin/notesos serve -p 8799        # in another terminal
SITE_DIR=/tmp/notesos-site CHROME="/path/to/Google Chrome for Testing" node tests/extension/youtube.js
```

The real YouTube can't be tested this way: it refuses automated browsers (empty caption files, playback stops after ~40 s).

## Pausing, speed and going back

`edge.js` checks what viewers actually do while watching. On a lesson with no captions (sound recorded): 0.5×, a pause, going back 15 s and 2×; each recorded piece must start at the right video time and speed. On a lesson with captions: no screenshots while paused, 0.5×, going back 15 s, 2×, then the end (which makes notes: real Claude calls, about $0.10–0.25), then playing it again from the start, which must not start another capture or remake the notes. `ONLY=A` runs just the first lesson, with no Claude calls. Delete the two `jobs/cap-*` folders and `notes/edge-lesson` afterwards.

```bash
.venv/bin/notesos serve -p 8799        # in another terminal
SITE_DIR=/tmp/notesos-site AUDIO_DIR=/tmp/notesos-audio CHROME="/path/to/Google Chrome for Testing" node tests/extension/edge.js
```

## Where screenshots come from

`grab.js` checks that screenshots are read from the video itself when the page is allowed to: full size, with nothing drawn on top. A same-site video in a 480 px player with a red box over it must give 1280 px frames without the box. Video from another site falls back to tab screenshots at the player's size. An all-black video gives no screenshots and says the player blocks them. No Claude calls; it deletes its test lessons.

```bash
.venv/bin/notesos serve -p 8799        # in another terminal
SITE_DIR=/tmp/notesos-site CHROME="/path/to/Google Chrome for Testing" node tests/extension/grab.js
```

## Screenshots on change

`scenes.js` plays a test lesson drawn by `make_scenes_clip.py`. The lesson has a slide with a webcam box, a 2-second slide, a crossfade, a slide that gains a bullet, a scrolling code page and a talking head. The test plays 0–20 s, pauses, goes back to 2 s and plays to 45 s. It checks that:

- the 2-second slide and the new bullet are caught,
- nothing is taken mid-fade or mid-scroll,
- the talking head gets only backup screenshots,
- the timeline sent to the server has two stretches with the changes in them.

No Claude calls; it deletes its test lesson.

```bash
.venv/bin/notesos serve -p 8799        # in another terminal
.venv/bin/python tests/extension/make_scenes_clip.py /tmp/notesos-scenes/scenes.webm
SCENES_DIR=/tmp/notesos-scenes CHROME="/path/to/Google Chrome for Testing" node tests/extension/scenes.js
```

## Comparing notes before and after a change

`tests/quality/compare.py` makes notes for the same lesson two ways and shows them side by side, with each version's Claude cost and how many words can be read in its screenshots (tesseract). It uses either one job with two settings, or two captures of the same lesson. It works on copies in `jobs/_compare/`, makes real Claude calls (one notes run per side) and asks first.

```bash
.venv/bin/python tests/quality/compare.py jobs/<old-capture> jobs/<new-capture>
.venv/bin/python tests/quality/compare.py jobs/<job> --b max_frames_per_section=4
# a downloaded video: old 4 s timer (A) against capture on change (B); screenshots are taken again for each side
.venv/bin/python tests/quality/compare.py jobs/file-<id> --a capture_on_change=false
```

## Lessons with no captions (audio)

`audio.js` plays a lesson with sound and no captions, at 1.5× with a pause and a seek, and checks that the extension recorded three pieces of sound with the right start times and speeds. `check_audio.py` then transcribes them with Whisper (no Claude calls) and compares each line with the reference transcript at the same video time.

```bash
# A clip with sound that Chromium can play (VP8 + Opus), from any job with a video file
ffmpeg -i <video> -t 150 -vf scale=960:-2 -c:v libvpx -deadline realtime -cpu-used 8 -b:v 600k -c:a libopus /tmp/notesos-audio/clip.webm
.venv/bin/notesos serve -p 8799        # in another terminal
AUDIO_DIR=/tmp/notesos-audio CHROME="/path/to/Google Chrome for Testing" node tests/extension/audio.js   # prints JOB=cap-…
.venv/bin/python tests/extension/check_audio.py jobs/cap-… jobs/<job the clip came from>
rm -rf jobs/cap-…
```

Not covered: the toolbar-click fallback (recording the whole tab with `tabCapture`), because a test browser can't click the toolbar button.
