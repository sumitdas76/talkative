# Talkative

Hold-to-talk dictation for Windows, ready the moment you install it.

**Free · Open source · Windows 10/11 · Cloud or fully offline**

![Hold Right Ctrl, speak, let go: your words are typed where your cursor is](assets/demo.gif)

[![Download for Windows](https://img.shields.io/badge/Download_for_Windows-TalkativeSetup.exe-2ea44f?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/sumitdas76/talkative/releases/latest/download/TalkativeSetup.exe)

Free, no account. Windows 10 or 11. The installer isn't code-signed yet, so
Windows may say "Windows protected your PC": click **More info → Run
anyway**. [What's new](https://github.com/sumitdas76/talkative/releases/latest)

Hold a key (or two, held together — configurable in Settings; default:
Right Ctrl), speak, release — your words are typed into whatever
application has focus. Slips of the tongue, filler words, and spoken
corrections are cleaned up on the way.

## Privacy

By default, Talkative processes dictation via Cloud — your audio goes to
a remote server for transcription and cleanup, then is discarded, not
stored. Prefer fully offline? Switch to On this PC in Settings → Speech any
time and download a voice model (0.5 to 0.7 GB). After that, your
audio and text never leave your PC.

Dictation history, if you turn it on in Settings > History, is always
stored only on your device, regardless of mode. In either mode the app
checks GitHub about once an hour for updates (nothing about you is sent), and
the Feedback box in Settings → About sends a message only when you
click Send.

Full details — every network request, what's sent, and to whom — are
in the [privacy policy](PRIVACY.md).

## Download

[Download TalkativeSetup.exe](https://github.com/sumitdas76/talkative/releases/latest/download/TalkativeSetup.exe)
(always the latest version), or see the
[latest release](https://github.com/sumitdas76/talkative/releases/latest) for
what's new and the SHA-256 checksum.

The installer is not code-signed yet, so Windows SmartScreen may warn you:
click **More info → Run anyway**. No administrator rights are needed.

## Requirements

- Windows 10 or 11, 64-bit
- A microphone
- An internet connection (Cloud mode, the default). Local mode needs a
  voice model instead: Best (about half Fast's mistakes, text in under a
  second; also Italian, Portuguese and Dutch) needs 0.7 GB of disk and
  up to 1.9 GB of memory, and is the default on PCs with 8 GB of memory
  or more. Fast needs 0.5 GB of disk and about 0.6 GB of memory. Local's
  optional grammar polish (Optimize Narration) needs 1.5 GB of disk and
  1.7 GB of memory more.

Talkative works right after installing — nothing to download first. If
you switch to Local mode, that download takes a couple of minutes; after
that it works fully offline.

## Updates

In Local mode, the app checks about once an hour for improved models and asks
before downloading anything. You can undo any update from Settings →
Models.

## Credits and licences

Talkative is MIT-licensed (see [LICENSE](LICENSE)). Local mode downloads
or bundles these, each under its own licence:

- **Best voice model:** [NVIDIA Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3),
  licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Talkative downloads the int8 (quantised) ONNX conversion made by the
  sherpa-onnx project ([csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8)),
  pinned to one version and checked against its SHA-256 hashes.
- **[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)** (Apache 2.0),
  which runs the Best model, with ONNX Runtime (MIT) inside it.
- **Fast voice model:** OpenAI Whisper small.en (MIT), via
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and
  CTranslate2 (MIT).
- **Optimize Narration:** Qwen2.5-1.5B-Instruct (Apache 2.0) on
  CTranslate2.

## Source

This repo holds both the source (`talkative/`) and the packaged
releases.
