# Privacy

Notes OS has no servers of its own and collects nothing about you. It runs on your computer (or a server you run), and the only outside service it calls is the AI model you configure.

## What stays on your machine

- Videos, transcripts, screenshots and notes, in `jobs/` and `notes/`.
- Sound recorded from a lesson with no captions, transcribed locally with Whisper.
- The extension token, in `~/.notesos/token` and in Chrome's extension storage.
- Note defaults you set in the extension's options, in `~/.notesos/note-settings.json` on the machine running the server. They are not stored in Chrome sync.
- Text read from screenshots with tesseract.

## What is sent to the AI model

To write notes, each section's transcript and the chosen screenshots go to Anthropic's API, or to Google Cloud Vertex AI if you set `provider: vertex`. If you set `model` to another company's model (for example `openai:...`), they go to that company instead; with `ollama:...` they stay on your computer. Their terms and data policies apply: [Anthropic](https://www.anthropic.com/legal/privacy), [Google Cloud](https://cloud.google.com/terms/cloud-privacy-notice).

## What the Chrome extension does

- It runs on every `http` and `https` page so it can notice a video by itself. Until you click **Start** (or choose **Always on this site**), it only looks for a playing video and sends nothing. Once you're recording a course, moving on to its next lesson keeps recording.
- While recording, it takes screenshots of the video, reads captions the player has loaded, and records the video's sound if there are no captions. It never records the microphone.
- It sends all of this only to the server address in its options (by default `http://127.0.0.1:8765`, your own machine).
- It doesn't track browsing, use analytics or send anything to the project's authors.

## YouTube and course sites

Downloading from YouTube is against YouTube's terms, and course sites have their own terms. Use Notes OS for personal study, and don't share notes or screenshots made from paid courses.
