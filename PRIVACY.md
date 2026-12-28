Talkative Privacy Policy
========================

Last updated: 2026-12-28

Talkative is a free, open-source Windows dictation app. This page lists
every way it talks to the internet, what is sent, and how to turn it
off. The source code in this repository is the reference: nothing is
sent that isn't described here.

Talkative has no accounts, no ads and no tracking across apps or sites.
During setup it asks whether it may send one anonymous usage count a
day, with no ID in it (see "Anonymous usage count" below); the box starts
unticked. If you installed Talkative before 1.4.0, the count may already
be on. The only diagnostics are the ones you can choose to send
(below).


Speech stays on your PC
-----------------------

Since version 1.3.28, speech recognition and cleanup run on your PC.
Your audio and the text you dictate are not sent anywhere, unless you
add your own Groq key or turn on diagnostic data (both below).

The first time Talkative starts, it downloads a voice model for the
language you pick. If you update from a version whose voice model is no
longer used, its replacement downloads by itself in the same way. Other
models download only when you choose them in Settings > Speech. They come from Hugging Face (English: NVIDIA Canary
180M Flash or Parakeet Unified EN 0.6B; Italian, Portuguese and Dutch:
Parakeet TDT 0.6B v3; Mostly Hindi: SraVaani 1.0; Optimize
Narration: "S1-mini" by "Superwhisper") or from GitHub (Hinglish: Maya
Transcribe; and llama.cpp, the engine that runs it and
S1-mini). Like any web request, Hugging Face or GitHub sees your IP
address; nothing about you or your dictation is sent with the download.

To spell names and terms correctly, Talkative reads up to 400 characters
of the text before the cursor when you start dictating. That text stays
on your PC. Password boxes are never read.

### Moving from Talkative Cloud (versions before 1.3.28)

Earlier versions could send dictation to Talkative's server, a
Cloudflare Worker run by the maintainer, which passed it to Groq and
Cloudflare Workers AI. If you used that, the update to 1.3.28 downloads
the voice model straight away, and until that download finishes your
dictation still goes through Talkative's server so you aren't left
without dictation. For those dictations, Talkative sends the recording,
a short hint text from your personal dictionary, up to 400 characters
of the text before the cursor, and an anonymous install ID (a random
number created on your PC, used only for a fair daily limit per
install). The server forwards them to Groq
(https://groq.com/privacy-policy/), or to Cloudflare Workers AI
(https://www.cloudflare.com/privacypolicy/) when Groq is unavailable,
and does not store your audio or text. It keeps two daily counts, by
install ID and by a scrambled form of your network address (scrambled
with a secret key and the date; the address itself is not stored), and
each count deletes itself two days later. Once the model is ready,
nothing more is sent this way.

Older versions keep using Talkative's server in the same way until
31 January 2027. They also send it the transcribed text to clean up its
grammar and, if you use the rewrite feature, the text you selected and
your instruction. After that date the server no longer accepts
dictation, so they need updating.

Version 1.3.28 deleted a saved own Groq key from your settings the
first time it started. If you update to this version from 1.3.27 or
older, a saved Groq key is kept and works as before (see below). A
saved Sarvam key is still deleted.


Your own Groq key (optional, off unless you add one)
----------------------------------------------------

In Settings > Speech you can add your own free Groq key, for English
dictation only. While it is on, each English dictation sends straight
from your PC to Groq (https://groq.com/privacy-policy/), in the US: the
recording, the vocabulary list from your personal dictionary (only if
one is in use) and up to 400 characters of the text before the cursor,
which helps spell names. Password boxes are never read. Nothing passes through any Talkative server. Groq says it
doesn't keep customer data by default, but may log it for up to 30 days
to check errors or abuse, and does not train on it. It has a zero data
retention setting at
https://console.groq.com/settings/data-controls. The key is stored
encrypted on your PC and sent only to Groq. Remove the key in
Settings > Speech to stop. Without a key, nothing is sent to Groq.


Other things Talkative does
---------------------------

- To fit a dictation into the middle of a sentence (no capital letter
  or full stop where the sentence carries on), Talkative reads a few
  words on either side of the cursor just before typing. This is done
  on your PC and is never sent anywhere or saved. Password
  boxes are never read.
- The microphone stays open for 4 seconds after each dictation, so
  that if you press the hotkey again to carry on, a word you started
  saying as you pressed isn't lost. During those seconds Talkative keeps
  only the last three-quarters of a second in memory, replacing it
  continuously. It is never saved, and it is only used if you press the hotkey again within the 4 seconds; then it
  becomes the start of that dictation. Otherwise it is discarded when
  the microphone closes. Windows' microphone icon shows this.
- Some microphones (often webcams) send silence for their first few
  tenths of a second, which cut off the first word. To find out, when
  Talkative starts (and when you change microphones) it opens the
  microphone it will use for about one second and measures how long
  that silence lasts. The sound itself is thrown away at once; only the
  measurement is kept, and only in memory. Bluetooth microphones are not
  checked this way, and nothing is checked before Talkative's first
  setup is done. If your microphone starts slowly, it stays open for 5 minutes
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
  Settings > General > Send feedback and click Send, that message, the image you attached
  to it (if any), and your anonymous install ID are emailed to the
  maintainer through FormSubmit
  (https://formsubmit.co), a form-to-email service. Nothing is sent
  unless you click Send.


Microsoft Store version
-----------------------

The Microsoft Store version is the same app, with the same settings and
the same network requests as above, with one difference: new versions of
Talkative come from the Microsoft Store, so it never asks GitHub whether
a newer app version exists. It still checks GitHub for
model updates, and it still checks for feedback replies, as described
above. Microsoft may collect its own install and crash data under the
Microsoft Store's terms, and shows the developer install counts and
crash reports from it in Microsoft's Partner Center.


Diagnostic data (off unless you turn it on)
-------------------------------------------

In Settings > About you can choose "Send diagnostic data to help fix
problems". It is off by default, and turning it on asks you to confirm.
While it's on, every dictation sends Talkative's server:

- the recording of that dictation (up to 55 seconds),
- what speech-to-text heard, the text after each cleanup step, and the
  text that was typed,
- whether it was pasted, and if not, why, plus the kind of box it went
  into (for example "a text box in Windows Terminal" -- the type of
  control, never its contents),
- your Talkative version, Windows version, the settings that affect the
  result (voice model, cleanup style, language), and your
  anonymous install ID (Settings > About shows its first 8 characters
  as your diagnostic ID).

The text before the cursor is never included, only how long it was.
Reports are stored on Talkative's server (Cloudflare) for 30 days, then
deleted, and only the maintainer can read them, to find and fix
problems. They are never sold or shared. Turn it off in the same place;
reports already sent are deleted when their 30 days are up, or sooner if
you ask through Send feedback.


Anonymous usage count (new installs: off unless you turn it on)
---------------------------------------------------------------

Setup asks for this with an unticked box. Until version 1.4.0 it was on
unless you turned it off; if you installed Talkative before then, it
stays as you had it, and the switch is in Settings > About.

While it is on, once a day, Talkative tells Talkative's server
(Cloudflare) that one copy of Talkative was used, so the maintainer
knows how many people use it. Exactly this is sent, nothing more:

- the app version,
- whether it runs on your PC, or still uses Talkative's server while
  its voice model downloads (see "Moving from Talkative Cloud"),
- how you installed it (installer, Microsoft Store, or from source),
- roughly how many dictations since the last count, as a range
  (0, 1-5, 6-20, 21-50 or more than 50), never what you dictated,
- three yes/no marks: whether this is the first count since you
  installed Talkative, the first this week, and the first this month
  (so weekly and monthly users can be counted without any ID).

No identifier of any kind is sent: not your install ID, not a code,
not a hash. The server keeps totals (for example "120 copies used on
3 December"), plus the short-lived address counter described next.
Your network address is not stored; a daily
count is filed under a scrambled form of it (secret key, new each day,
deleted two days later), to allow at most
20 of these a day from one address. Why: to know how many people use
Talkative, and to know when old
versions can be retired. Turn it off in Settings > About ("Send the
anonymous usage count"); nothing is sent from then on.


What stays on your PC
---------------------

- Your settings and personal dictionary.
- Suggested Auto Text entries: when you correct a name or term
  Talkative typed, it reads the box again a little later to notice the
  change, and keeps only the word pair (for example "Kuber Netties" ->
  "Kubernetes") to offer in Settings > Auto Text, where you can add or
  dismiss each one. The text of the box is not kept.
- Dictation history, only if you turn it on in Settings > General > History. It is
  never uploaded, and Delete history there removes it.
- A debug log, off by default, which holds dictated text (and the text
  read before the cursor) and the recordings of the last 30 dictations
  if turned on.
- An error log (errors.log) of program errors, so a problem can be
  diagnosed. It never contains dictated text and is never uploaded.

All of these are in %LOCALAPPDATA%\Talkative. The uninstaller offers to
delete that folder.


Your choices and rights
-----------------------

- Diagnostic data and, on new installs, the usage count are sent only
  with your permission. Switch either off at any time in
  Settings > About.
- You can ask for a copy of your diagnostic reports, or for them to be
  deleted. Send your diagnostic ID (Settings > About) with the request.
- You can also complain to your local data protection authority.
- Talkative's server runs on Cloudflare, feedback goes through
  FormSubmit and Groq is in the US, so data you choose to send may be
  handled outside your country.
- Talkative is not aimed at children. Please don't turn on diagnostic
  data if you are under 18. Groq requires its users to be 18 or older.


Contact
-------

Talkative is made by Sumit Das, an individual in India, who is
responsible for the data described here.

Privacy questions, requests and complaints: sumitdas76@gmail.com.

Other questions: open an issue at
https://github.com/sumitdas76/talkative/issues, or use Send feedback in Settings > General.
