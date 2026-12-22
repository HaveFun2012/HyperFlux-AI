# Why HyperFlux recommends Bolt

From version 2.1.0, HyperFlux setup recommends **NVIDIA Nemotron 3.5 Bolt E4B** (4.2 GB). Before that it
recommended Gemma 4 E2B, with Gemma 4 E4B as the larger option. Both Gemma models are still offered, and a model
you already use is never replaced.

## What Bolt is

Bolt is Google's Gemma 4 E4B with further training by NVIDIA. NVIDIA trained it to follow instructions, use tools
and stick to the information it is given. Because it is still a Gemma 4 model underneath, HyperFlux's thinking,
tools, pictures and recordings work with it as before.

## Why we changed

**It follows instructions better.** HyperFlux depends on this: the model decides when to search, reads the results
and answers from them. These are NVIDIA's own results for the 4-bit (Q4_K_M) versions; higher is better:

| Test | What it measures | Bolt | Gemma 4 E4B |
| :--- | :--- | ---: | ---: |
| IFBench | Following exact instructions | 64.0 | 42.7 |
| IHEval | Putting the app's rules first when instructions conflict | 82.4 | 66.6 |
| MultiChallenge | Long conversations | 55.6 | 39.4 |
| GaRAGe | Answering from sources | 40.7 | 30.9 |
| Tau2-Bench | Completing tasks with tools | 52.3 | 38.7 |
| When2Call | Knowing when to use a tool | 60.5 | **61.1** |
| EQ-Bench 3 | Emotional understanding | 38.2 | **39.8** |

**It is smaller.** The file is 4.2 GB, against 5.1 GB for the Gemma 4 E4B we offer.

**It worked well in HyperFlux.** We tried both on a laptop with a GTX 1050 (4 GB) and 8 GB of RAM:

- Both chose correctly between searching, calculating and just answering in nearly all of 12 questions.
- Bolt's answers were shorter and closer to the question.
- Both read the same test picture correctly and understood the same short recording.
- With HyperFlux 2.1.0's search changes, Bolt answered "What is DLSS 5?" correctly from the web. Asked if 8 GB of
  graphics memory is enough for today's games, it said yes for 1080p, and explained where it falls short.

This was a small check, not a benchmark.

## What to know before choosing it

- **NVIDIA lists Bolt as text only.** Pictures and recordings work in HyperFlux through Gemma 4 E4B's own picture and
  sound file, but NVIDIA doesn't promise it. If they matter most to you, Gemma 4 E4B is the safer choice.
- **It is a tight fit on 8 GB of RAM.** It ran on our test laptop because part of it sits on the graphics card, with
  little memory left over. With 8 GB of RAM and no graphics card, choose Gemma 4 E2B.
- **Its general knowledge is as old as Gemma's**, from around January 2025. NVIDIA's extra training data runs to
  May 2026, but that training was for skills, so don't count on it for news. HyperFlux searches the web for recent things.
- **It still makes mistakes.** On its own, it described a real product when asked about a similar one we had made up.
  HyperFlux now searches for named products and tells it when the results never mention that name, but check anything
  important.
- **More speed doesn't apply to it yet.** That setting is only for the Gemma 4 E4B file it was measured with.
- **We tested a smaller version than NVIDIA measured** (Q3_K_XL, not Q4_K_M), so the scores above may not match
  exactly.

## Which one should I pick?

| Your PC | Choose |
| :--- | :--- |
| 12 GB of RAM or more, or 8 GB with a 4 GB graphics card | Bolt |
| 8 GB of RAM and no graphics card | Gemma 4 E2B |
| 16 GB of RAM, and you mostly use pictures or recordings | Gemma 4 E4B |

To change model, use the model menu in HyperFlux, or the **Change HyperFlux model** shortcut in the Start menu to
download another one.

## The exact file

`NVIDIA-Nemotron-3.5-Bolt-E4B-UD-Q3_K_XL.gguf` from
[unsloth/NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF](https://huggingface.co/unsloth/NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF),
4,219,133,120 bytes, checked by SHA-256 after the download:

`3f8032b9d2c18536c4ac51b97959a563cc27434de99823640c98147edc62ce9b`

Bolt is released under the [OpenMDW License 1.1](https://openmdw.ai/license/1-1/), and the Gemma 4 model it is built
on under the Apache License 2.0. HyperFlux doesn't include the model; setup downloads it from Hugging Face after you
accept the licence.

Sources: [NVIDIA's model card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16) (scores, licence,
training dates) and a [third-party Gemma 4 transparency
document](https://aial.ie/research/gpai-training-transparency/archive/Gemma_4_2028_08_03.pdf) (Gemma's January 2025
date).
