# YouTube video pipeline (Phase 5)

The **YouTube video pipeline** workflow turns a topic into a finished, narrated video with a
thumbnail and subtitles. Publishing is a separate step that always waits for your approval.

Everything the pipeline runs is free and local: the scripts come through the model gateway
(and its budget checks), the voice-over is ffmpeg's built-in **flite** speech synthesiser,
slides and thumbnails are drawn with Pillow, and ffmpeg renders the video. No paid voice,
video or image service is called.

## Steps

| Step | Who | What it does |
| --- | --- | --- |
| brief | Video Producer (`video.create`) | Starts a video project for the run. |
| notes | Content Researcher (`kb.search`) | Finds your own notes on the topic (K-ids). |
| similar | Content Researcher (`youtube.search`) | Similar public videos (Y-ids), with your own YouTube Data API key. Skipped, not failed, without a key. |
| plan | Content Strategist | Audience, angle, outline and the facts the script may use. |
| draft | Scriptwriter | Narration in scenes, then a JSON block with title, description, tags and scenes. |
| review | Script Reviewer | Unsupported claims, pacing and YouTube policy risks; `VERDICT:` line. |
| script | Scriptwriter | Applies the review. **Waits for your approval** (you can edit it). |
| save_script | Video Producer (`video.save_script`) | Splits the script into scenes and saves the metadata. |
| voice | Video Producer (`media.voiceover`) | Narrates each scene with flite (voices `slt`, `rms`, `awb`, `kal`). |
| render | Video Producer (`media.render`) | One 1080p slide per scene, timed to the narration; H.264 + AAC MP4 and an SRT subtitle file. |
| thumbnail | Video Producer (`media.thumbnail`) | 1280x720 JPEG from the title. |
| package | Video Producer (`video.summary`) | Summary of the package and what's left to do. |

If the script has no JSON block (for example when the offline demo model wrote it), the text
is split into scenes at its headings and the topic becomes the title. Demo scripts still
render, but every slide carries a **DEMO CONTENT** banner, the thumbnail is marked, and the
video, its files and the Videos page are all flagged as demo.

The result is a clean narrated slide video. It is honest about what it is: a draft you can
publish as is or take into your own editor (all files can be downloaded from the Videos page).
Generated footage, AI avatars and paid voices are not included, because they need paid
services.

## Publishing

1. An admin sets up a Google Cloud OAuth client (YouTube Data API v3 and YouTube Analytics
   API enabled, redirect URI `https://<your host>/api/youtube/callback`) and sets
   `TRACEFORGE_YOUTUBE_CLIENT_ID`, `TRACEFORGE_YOUTUBE_CLIENT_SECRET` and
   `TRACEFORGE_YOUTUBE_REDIRECT_URI`.
2. Uploading stays off until the deployment also sets `TRACEFORGE_YOUTUBE_PUBLISH_ENABLED=true`.
3. You choose **Connect YouTube** on the Videos page and allow access. The OAuth refresh token is
   encrypted into your secret vault (`youtube_refresh_token`); it never reaches a prompt, a log
   or the browser. **Disconnect** revokes it with Google and deletes it.
4. On a finished video, **Publish to YouTube** queues a one-step "Publish a video to YouTube"
   run. `youtube.publish` is an *external* tool, so the run stops at an approval showing the
   exact title, privacy, tags and description. You can edit them there. Nothing is sent to
   YouTube before you approve; rejecting puts the video back to *ready*.
5. After approval the video is uploaded with YouTube's resumable upload, then the thumbnail is
   set. Custom thumbnails need a verified channel; if YouTube refuses, the run says so and the
   video is still published.

Videos default to **private**. A scheduled time uploads the video as private and YouTube makes
it public at that time. There is no auto-publish: every upload needs its own approval. An
auto-publish permission would need its own setting, audit trail and limits, and isn't built.

## Statistics

On a published video, **Refresh statistics** reads views, likes and comments from the YouTube
Data API and, when available, watch time, average view duration and subscribers gained from the
YouTube Analytics API (which lags by a few days). Each refresh is stored, so the page shows the
trend. Nothing is invented: a video with no refresh shows no numbers.

## Limits and safety

- Media files live under `TRACEFORGE_MEDIA_ROOT`, one folder per user and video. They are served
  only through signed links that expire after an hour and only work for the owner's files.
- `TRACEFORGE_MEDIA_MAX_VIDEO_SECONDS` (default 15 minutes) caps a script's length;
  `TRACEFORGE_MEDIA_MAX_USER_BYTES` (default 2 GB) caps each user's storage.
- ffmpeg runs as a subprocess with an argument list (no shell) and a time limit; the text to
  speak is passed in a file, never inside the filter string.
- Search results from YouTube are untrusted data, scanned for instruction-like text like every
  other tool output.
- Deleting a video removes its files and is audited; connecting, disconnecting and publishing
  are audited too.

## Server requirements

`ffmpeg` and `ffprobe` on the PATH, built with `libflite` for the voice-over (Debian and Ubuntu's
`ffmpeg` package is) and `libx264`. Without flite the voice-over step fails with a clear message;
the `silent` engine makes a silent track to record over instead. The DejaVu fonts are used when
installed (`fonts-dejavu-core`), otherwise Pillow's built-in font.
