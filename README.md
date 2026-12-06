# Talkative

Hold-to-talk dictation for Windows, ready the moment you install it.

**Free · Open source · Windows 10/11 · Works offline**

![Hold a key, speak, let go: your words are typed where your cursor is](assets/demo.gif)

[![Download for Windows](https://img.shields.io/badge/Download_for_Windows-TalkativeSetup.exe-2ea44f?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/sumitdas76/talkative/releases/latest/download/TalkativeSetup.exe)

Free, no account. Windows 10 or 11. The installer isn't code-signed yet, so
Windows may say "Windows protected your PC": click **More info → Run
anyway**. [What's new](https://github.com/sumitdas76/talkative/releases/latest)

Hold a key of your choice (or two held together, set in Settings), speak,
and let go: your words are typed into whatever app has focus. Filler
words, slips of the tongue and spoken corrections are cleaned up on the
way.

## Privacy

Talkative turns speech into text on your PC. Your audio and what you
dictate never leave it, unless you choose to send diagnostic data. After
the one-time voice model download it works with no internet connection.

Dictation history, if you turn it on in Settings > General, is stored only
on your PC. The app checks GitHub about once an hour for updates (nothing
about you is sent), sends one anonymous usage count a day that you can
turn off, and Send feedback in Settings > General sends a message only
when you click Send.

Every network request, what's in it and where it goes are listed in the
[privacy policy](PRIVACY.md).

Versions before 1.3.28 could process dictation online ("Cloud"). That
service closes on 31 January 2027; update to keep dictating.

## Download

[Download TalkativeSetup.exe](https://github.com/sumitdas76/talkative/releases/latest/download/TalkativeSetup.exe)
(always the latest version), or see the
[latest release](https://github.com/sumitdas76/talkative/releases/latest) for
what's new and the SHA-256 checksum. Talkative is also in the
[Microsoft Store](https://apps.microsoft.com/detail/9P8Z1PQK49C2).

The installer is not code-signed yet, so Windows SmartScreen may warn you:
click **More info → Run anyway**. No administrator rights are needed.

## Requirements

- Windows 10 or 11, 64-bit
- A microphone
- Disk and memory for a voice model, downloaded once when you first start
  Talkative (a few minutes on a normal connection):
  - **Best** (the default on PCs with 8 GB of memory or more): 0.7 GB of
    disk, up to 1.9 GB of memory. About half Fast's mistakes, text in
    under a second; also Italian, Portuguese and Dutch.
  - **Fast**: 0.5 GB of disk, about 0.6 GB of memory. English only.
  - Optional grammar polish (Optimize Narration): 1.5 GB of disk and
    1.7 GB of memory more.

## Updates

The app checks about once an hour for a new version and for improved
models, and asks before downloading anything. A model update can be undone
in Settings → Speech.

## Credits and licences

Talkative is MIT-licensed (see [LICENSE](LICENSE)). It downloads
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
