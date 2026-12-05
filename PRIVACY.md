Talkative Privacy Policy
========================

Last updated: 2026-11-23

Talkative is a free, open-source Windows dictation app. This page lists
every way it talks to the internet, what is sent, and how to turn it
off. The source code in this repository is the reference: nothing is
sent that isn't described here.

Talkative has no accounts, no ads and no tracking across apps or sites.
It sends one anonymous usage count a day, with no ID in it (see
"Anonymous usage count" below; you can turn it off). The only
diagnostics are the ones you can choose to send (below).


Your choice: Cloud or Local
---------------------------

The first time Talkative starts, it asks whether to process dictation
in the Cloud or Locally on your PC. Dictation doesn't start until
you've answered, so nothing is sent before you choose. You can change
this at any time in Settings > Speech.

### Cloud mode

Each time you dictate, Talkative sends:

- The audio recording of that dictation (while you hold the hotkey;
  recordings with no speech in them are not sent at all), and a
  short hint text built from your personal dictionary words, so names
  and terms you added are recognized.
- Up to 400 characters of the text just before the cursor in the box
  you're dictating into, sent with the audio so names and terms already
  there are spelled the same way, then discarded. Password boxes are
  never read.
- The transcribed text, for grammar and punctuation cleanup.
- The language you speak in, if you picked one other than English
  under Cloud in Settings, so the speech is transcribed in that language.
- An anonymous install ID: a random number created on your PC the first
  time Talkative runs. It isn't tied to your name, email, or device,
  and is used only to enforce a fair daily usage limit per install.

These go to Talkative's server, a Cloudflare Worker run by the
Talkative maintainer (talkative-cloud.sumitdas76.workers.dev), which
forwards the audio and text to:

- Groq, for speech-to-text (including "Indian English") and grammar
  cleanup.
  Privacy policy: https://groq.com/privacy-policy/
- Cloudflare Workers AI, as a backup for speech-to-text and grammar
  cleanup when Groq is unavailable.
  Privacy policy: https://www.cloudflare.com/privacypolicy/

Talkative's server does not store or log your audio or text, unless you
turn on diagnostic data (see "Diagnostic data" below). It keeps
two counts, both reset every day: how many requests each install ID
made today, and how many came from each network address today. The
address itself is not stored, only a scrambled form of it that the count
is filed under. It is scrambled with a secret key and the date, so it
can't be turned back into the address and a new one is used each day,
and each count deletes itself two days later. Rewrites of selected text
have their own daily and per-minute counts, kept the same way. The
services above process your data under
their own policies, linked above.

### Cloud mode with your own Groq key (optional)

In Settings > Speech (Expert) you can paste your own free Groq
key. Talkative then sends the audio, the hint text, the text before
the cursor and the transcribed text straight to Groq
(api.groq.com) under your own Groq account and Groq's terms, not
through Talkative's server, and without the install ID. Talkative's
server is used only when your key doesn't work for a dictation (Groq
refused it, its daily limit is used up, or Groq can't be reached).

The key is stored on your PC in settings.json, encrypted with Windows
so that only your Windows account on this PC can read it. It is sent
only to Groq, and never written to a log. Switching back to the shared
key keeps it saved, so you can switch again later; Remove key in the
same place deletes it.

### Cloud mode with your own Sarvam key (optional)

For Indian English and Hindi you can paste a key from your own Sarvam
AI account in Settings > Speech (Expert). Sarvam AI is a company in
India with a paid speech-to-text service; the account, its credit and
any charges are between you and Sarvam. When Sarvam is picked for
Indian English, or Hindi is picked (Hindi only works with your Sarvam
key), Talkative sends the audio straight to Sarvam (api.sarvam.ai), not
through Talkative's server and without the install ID, together with
up to 50 spelling hints: the typed words from your personal
dictionary and, when the text before the cursor is captured (as
described for Cloud mode above), up to 20 capitalised words from it.
Sarvam processes them under your account and Sarvam's terms.
Privacy policy: https://www.sarvam.ai/privacy-policy

Sarvam keeps data sent to its API until the account owner sets a
retention period. The setup guide in Settings > Speech asks you to
set Settings > Workspace > Data policy to "No retention (0 days)" in
your Sarvam dashboard. Whether Sarvam may use your data to improve
its models depends on your consent there; check your Sarvam data
settings.

The text Sarvam returns then goes through grammar cleanup the same
way as other Cloud dictations (Talkative's server, or your own Groq
key), except Hindi typed in Hindi script, in English letters or as
mixed Hindi and English, which skips it. Hindi translated into
English is cleaned up like English.

If Sarvam can't take an Indian English dictation (key refused,
credit used up, limit reached, or Sarvam unreachable), that dictation
goes to Talkative Cloud instead. A Hindi dictation is never sent
anywhere else: nothing is typed, and the recording stays in memory
for up to 10 minutes so you can retry it from the tray menu, then it
is dropped. It is never written to disk unless debug logging is on.

Checking a key sends one second of silence to Sarvam, which costs
about Rs 0.01 of your credit. The key is stored on your PC in
settings.json, encrypted with Windows so that only your Windows
account on this PC can read it. It is sent only to Sarvam, never to
Talkative's server, and never written to a log.

### Rewriting selected text (Cloud only)

When you select text and hold the rewrite key, Talkative reads the
selected text (up to 4,000 characters) and sends it with your spoken
instruction to Groq: through Talkative's server, or straight to Groq
with your own key, as above. Only then: selecting text on its own sends
nothing. Where an app doesn't let Talkative read the selection, it
copies it with Ctrl+C and puts your clipboard back afterwards. The
selected text is not stored on Talkative's server and is not included
in diagnostic data (only its length is). Rewriting isn't available in
Local mode.

### Cleaning up what Talkative typed (Cloud only)

When you tap the rewrite key, Talkative reads the text before the cursor
to find what it typed there itself (up to 2,000 characters), and sends
only that text to Groq to fix its punctuation: through Talkative's server,
or straight to Groq with your own key, as above. Text you typed yourself
is never sent; if you changed what Talkative typed, nothing is sent at
all. Nothing is sent unless you tap the key. The text is not stored on
Talkative's server and is not included in diagnostic data. Cleaning up
isn't available in Local mode.

### Local mode

Speech recognition and cleanup run entirely on your PC. After the
one-time download of the voice model (Best: NVIDIA Parakeet TDT 0.6B v3,
or Fast: Whisper small.en) and the grammar model, if you turn
on Optimize Narration, from Hugging Face,
your audio and text never leave your computer. To spell names and terms
correctly, Talkative reads up to 400 characters of the text before the
cursor when you start dictating (never from password boxes); in Local
mode that text stays on your PC.


Things that happen in both modes
--------------------------------

- To fit a dictation into the middle of a sentence (no capital letter
  or full stop where the sentence carries on), Talkative reads a few
  words on either side of the cursor just before typing. This is done
  on your PC in both modes and is never sent anywhere or saved. Password
  boxes are never read.
- The microphone stays open for 4 seconds after each dictation, so
  that if you press the hotkey again to carry on, a word you started
  saying as you pressed isn't lost. During those seconds Talkative keeps
  only the last three-quarters of a second in memory, replacing it
  continuously. It is never saved, and it is only used (and in Cloud
  mode sent) if you press the hotkey again within the 4 seconds; then it
  becomes the start of that dictation. Otherwise it is discarded when
  the microphone closes. Windows' microphone icon shows this.
- Some microphones (often webcams) send silence for their first few
  tenths of a second, which cut off the first word. To find out, when
  Talkative starts (and when you change microphones) it opens the
  microphone it will use for about one second and measures how long
  that silence lasts. The sound itself is thrown away at once; only the
  measurement is kept, and only in memory. Bluetooth microphones are not
  checked this way, and nothing is checked before you've picked Cloud or
  Local. If your microphone starts slowly, it stays open for 5 minutes
  after each dictation instead of 4 seconds, in the same way as above:
  only the last three-quarters of a second is kept in memory, and it is
  only used if you press the hotkey again in that time. Windows'
  microphone icon shows both.

- Update checks, about once an hour while Talkative runs. Talkative
  downloads a small public file from GitHub to see whether a newer app
  version or model update exists. Nothing about you or your dictation is sent; like any web
  request, GitHub sees your IP address. Updates are only downloaded
  when you click Update.
- Feedback replies, once a day. Talkative downloads a public file from
  GitHub that holds replies to feedback messages, and checks it for
  your install ID. The check happens on your PC, and nothing is sent
  apart from the plain request itself.
- Feedback you choose to send. If you type a message in
  Settings > About and click Send, that message, the image you attached
  to it (if any), and your anonymous install ID are emailed to the
  maintainer through FormSubmit
  (https://formsubmit.co), a form-to-email service. Nothing is sent
  unless you click Send.


Microsoft Store version
-----------------------

The Microsoft Store version is the same app, with the same settings and
the same network requests as above, with one difference: new versions of
Talkative come from the Microsoft Store, so it never asks GitHub whether
a newer app version exists. In Local mode it still checks GitHub for
model updates, and it still checks for feedback replies, as described
above. Microsoft may collect its own install and crash data under the
Microsoft Store's terms, and shows the developer install counts and
crash reports from it in Microsoft's Partner Center.


Diagnostic data (off unless you turn it on)
-------------------------------------------

In Settings > About you can choose "Send diagnostic data to help fix
problems". It is off by default, and turning it on asks you to confirm.
While it's on, every dictation sends Talkative's server, in either mode:

- the recording of that dictation (up to 55 seconds),
- what speech-to-text heard, the text after each cleanup step, and the
  text that was typed,
- whether it was pasted, and if not, why, plus the kind of box it went
  into (for example "a text box in Windows Terminal" -- the type of
  control, never its contents),
- your Talkative version, Windows version, the settings that affect the
  result (Cloud or Local, cleanup style, speech service), and your
  anonymous install ID (Settings > About shows its first 8 characters
  as your diagnostic ID).

The text before the cursor is never included, only how long it was.
Reports are stored on Talkative's server (Cloudflare) for 30 days, then
deleted, and only the maintainer can read them, to find and fix
problems. They are never sold or shared. Turn it off in the same place;
reports already sent are deleted when their 30 days are up, or sooner if
you ask through the Feedback box.


Anonymous usage count (on unless you turn it off)
-------------------------------------------------

Once a day, in either mode, Talkative tells Talkative's server
(Cloudflare) that one copy of Talkative was used, so the maintainer
knows how many people use it. Exactly this is sent, nothing more:

- the app version,
- whether you use Cloud, Cloud with your own Groq key, or Local,
- how you installed it (installer, Microsoft Store, or from source),
- roughly how many dictations since the last count, as a range
  (0, 1-5, 6-20, 21-50 or more than 50), never what you dictated,
- three yes/no marks: whether this is the first count since you
  installed Talkative, the first this week, and the first this month
  (so weekly and monthly users can be counted without any ID).

No identifier of any kind is sent: not your install ID, not a code,
not a hash. Nothing in it can be traced back to you or your PC, and the
server keeps only totals (for example "120 copies used on 3 December").
Your network address is not stored; as with Cloud requests, a daily
count is filed under a scrambled form of it (secret key, new each day,
deleted two days later), to allow at most
20 of these a day from one address. Why: to know how many people use
Talkative, to plan the free Cloud capacity, and to know when old
versions can be retired. Turn it off in Settings > About ("Send the
anonymous usage count"); nothing is sent from then on.


What stays on your PC
---------------------

- Your settings and personal dictionary.
- Suggested Auto Text entries: when you correct a name or term
  Talkative typed, it reads the box again a little later to notice the
  change, and keeps only the word pair (for example "Kuber Netties" ->
  "Kubernetes") to offer in Settings > Auto Text. The text of the box is
  not kept. Turn this off in Settings > Dictation > Accuracy.
- Dictation history, only if you turn it on in Settings > History. It is
  never uploaded, in either mode, and Delete history there removes it.
- A debug log, off by default, which holds dictated text (and the text
  read before the cursor) and the recordings of the last 30 dictations
  if turned on.
- An error log (errors.log) of program errors, so a problem can be
  diagnosed. It never contains dictated text and is never uploaded.

All of these are in %LOCALAPPDATA%\Talkative. The uninstaller offers to
delete that folder.


Contact
-------

Questions: open an issue at https://github.com/sumitdas76/talkative/issues,
or use the Feedback box in Settings > About.
