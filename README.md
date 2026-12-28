# Talkative

Private dictation for Windows. Hold a key, speak, let go. Your voice stays
on your PC unless you choose otherwise.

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

Talkative turns speech into text on your PC, in English and Hindi (beta). There
is no account, and by default no server hears you. Once the voice model is
downloaded, you can switch off your Wi-Fi and keep dictating.

Your voice leaves the PC only if you choose one of these, and both start
switched off:

- online English dictation with your own Groq key (this also sends a
  little of the text before the cursor)
- diagnostic data, to help fix a problem

If you are updating from a version before 1.3.28 that worked online,
dictation stays online until the voice model has downloaded.

Dictation history, if you turn it on in Settings > General, is stored only
on your PC. The app checks GitHub about once an hour for updates (nothing
about you is sent). Setup asks whether it may send an anonymous usage
count once a day; the box starts unticked. If you installed Talkative
before 1.4.0, the count may already be on; the switch is in
Settings > About. Send feedback in Settings > General sends a message only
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
  - **English:** 0.2 GB of disk and about 0.9 GB of memory. The larger
    **Names and terms** model needs 0.7 GB of disk and about 1.6 GB of
    memory.
  - **Mostly Hindi** (beta): 0.7 GB of disk and about 1 GB of memory.
  - **Hinglish** (beta, optional): 0.9 GB of disk and about 1.4 GB of
    memory.
  - Optional grammar polish (Optimize Narration) is a separate download.

## Updates

The app checks about once an hour for a new version and for improved
models, and asks before downloading an update. When a new version replaces
the voice model you use, the new model downloads by itself. A model update can be undone
in Settings → Speech.

## Credits and licences

Talkative is MIT-licensed (see [LICENSE](LICENSE)). It downloads
or bundles these, each under its own licence:

- **English voice model:** [NVIDIA Canary 180M Flash](https://huggingface.co/nvidia/canary-180m-flash),
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), in the int8 ONNX
  conversion made by the [sherpa-onnx project](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8).
- **"Names and terms" voice model:** [NVIDIA Parakeet Unified EN 0.6B](https://huggingface.co/nvidia/parakeet-unified-en-0.6b),
  licensed by NVIDIA Corporation under the
  [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/),
  in the int8 ONNX conversion made by the
  [sherpa-onnx project](https://huggingface.co/csukuangfj2/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming).
  Someone still dictating in Italian, Portuguese or Dutch gets
  [NVIDIA Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)
  instead, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), in the
  same project's [int8 ONNX conversion](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8).
- **"Mostly Hindi" voice model:** [SraVaani 1.0](https://huggingface.co/ARTPARK-IISc/SraVaani-1.0)
  by SPIRE Lab and ARTPARK, IISc Bangalore (MIT), in an
  [int8 ONNX conversion](https://huggingface.co/chrissmartin/sravaani-1.0-int8-onnx).
- **"Hinglish" voice model:** [Maya Transcribe](https://huggingface.co/maya-research/maya-transcribe)
  by Maya Research (Apache 2.0), based on Qwen3-ASR-0.6B. Talkative
  converted it to 8-bit GGUF.
- **Optimize Narration:** ["S1-mini" by "Superwhisper"](https://huggingface.co/superwhisper/s1-mini-GGUF)
  (Apache 2.0 with a naming term).
- **Hindi word lists:** built from [wordfreq](https://github.com/rspeer/wordfreq)
  by Robyn Speer, [Aksharantar](https://huggingface.co/datasets/ai4bharat/Aksharantar)
  by AI4Bharat and the CMU Pronouncing Dictionary. These lists are
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); see
  [their notice](talkative/data/hindi/NOTICE.txt).
- **Engines:** [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0),
  [ONNX Runtime](https://github.com/microsoft/onnxruntime) (MIT) and
  [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT).

The full licence texts, including every library inside the app, are in
[THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

## Source

This repo holds both the source (`talkative/`) and the packaged
releases.
