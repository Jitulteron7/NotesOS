# Browser extension

For lessons you can't download (Udemy, Coursera, DeepLearning.AI and any page with an HTML5 video), the Chrome extension in `extension/` sends screenshots and captions while you watch, and a local server turns each lesson into the same notes. Design and roadmap: [live-capture-plan.md](design/live-capture-plan.md).

<table>
  <tr>
    <td align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/popup-recording-dark.png">
        <img src="assets/screenshots/popup-recording-light.png" alt="The extension popup while a lesson is being recorded" width="300">
      </picture><br>
      <sub><b>Recording a lesson</b><br>screenshots and caption lines as you watch</sub>
    </td>
    <td align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/popup-done-dark.png">
        <img src="assets/screenshots/popup-done-light.png" alt="The extension popup after the notes are ready, with Open notes, Remake notes and Course book buttons" width="300">
      </picture><br>
      <sub><b>Notes ready</b><br>open the notes or the course book, remake with new settings</sub>
    </td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/options-dark.png">
    <img src="assets/screenshots/options-light.png" alt="The extension options page with note settings: style, format, language, model and effort" width="560">
  </picture><br>
  <sub><b>Note settings</b>: defaults for every lesson, saved on your server. Changed values are tagged.</sub>
</p>

<sub>The screenshots show the real extension pages with demo data.</sub>

## Set it up

1. Start the server and keep it running: `notesos serve` (prints a token).
2. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose the `extension` folder.
3. In the extension's **Options**, paste the token and click **Save and test**. The same page has **Note settings**: style, format, language, model and the rest of the note options. What you save there is the default for every lesson you capture. It is stored in `~/.notesos/note-settings.json` on the machine running the server, and anything you leave alone keeps following `config.yaml`. The command line is unchanged.
4. Play a lesson. A card asks **Make notes from this video?** Click **Start** (or **Always on this site**). A pill shows it's recording; when the video ends, or you click **Make notes now**, it shows the cost and time. Click **Make notes** and **Open notes** appears when they're done; **Not now** leaves the lesson waiting in the popup. Moving on to the next lesson keeps recording.

## What it captures

The extension reads the captions the player has already loaded (its subtitle track, or the caption file it downloads) and takes a screenshot whenever the picture changes and settles (a new slide, the next bullet, code after it stops scrolling), read from the video itself at full size. Where the page can't read the video's pixels (DRM, video from another site), it screenshots the tab every 4 seconds of video instead. On Udemy, Coursera and DeepLearning.AI it also names the course, so lessons are grouped in `notes/<course>/`. Pages that were open before you installed the extension need a reload.

## Course books

When two or more lessons of a course have notes, `notesos serve` also keeps a course book at `notes/<course>/index.html`: every finished lesson in the order you watched it, with a course overview, one merged glossary and review questions across lessons (the popup's **Course book** button opens it). To build it yourself:

```bash
notesos course                   # list courses
notesos course "machine learning" # build that course's book (name or part of it)
```

## Lessons without captions

If a lesson has no captions at all, the extension records the video's sound instead (only that video, never the microphone), in pieces tied to the video time, and `notesos serve` transcribes it with Whisper on your Mac. If a player won't give its sound to the page, click the Notes OS toolbar button once on that tab and Chrome lets the extension record the tab's sound instead (Chrome then shows its "sharing this tab" marker).

## Where lessons are saved

```bash
notesos finish cap-1a2b3c4d5e6f   # rebuild notes for a captured lesson by hand
```

Captured lessons are saved in `jobs/cap-<id>/`. Their notes go to `notes/<course>/<lesson>/`. The server listens only on your own machine (unless you [deploy it](setup.md#docker)), and every request except `/health` and `/notes` needs the token in `~/.notesos/token`.
