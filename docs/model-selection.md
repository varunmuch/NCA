# Choosing the model, and reading scanned documents (phase 7)

Run this phase first. Every later baseline, eval and load test depends on the final model.

## The decision

- **One model for everything a student sees.** Start with **Gemma 3 12B**. If it cannot hold the counselor's rules as well as today's model (one question, reflecting the student, staying grounded, crisis handling), try **Mistral Small 3.2 24B** in an 8-bit or 4-bit build. Keep today's Qwen as the fallback.
- **Not gpt-oss-20b for live replies.** Reasoning models think at length, which is slow for a 120-word answer; two models on one 40 GB GPU share memory and compute, so replies slow down under load; a reasoning step followed by a response step doubles the delay and the ways a turn can fail; and I could not confirm it works with your guided-JSON setup.
- **A second model only for background jobs** (plans, roadmaps, summaries), never a live reply, and only if the evals show a gain and the load test shows both models fit. Try the same model for those jobs first.
- **Scans are parsed to text locally before any model sees them.** The chat model then only reads text.

## What was checked, and what was not

Checked this session:
- Your repo: page images reach the model in exactly one place, `document_service._vision_transcribe_pdf`, used only for PDFs with little extractable text. `llm.py` divides by a fixed 3.5 characters per token "for Qwen". `infra/run-vllm.sh` hard-codes the Qwen AWQ model, `--trust-remote-code` and the `:latest` image; `infra/BASELINE.md` records vLLM 0.28.0 on an A100 40 GB.
- Mistral Small 3.2 24B Instruct 2506: Apache 2.0. Its model card says about 55 GB of GPU memory in bf16 or fp16, so on 40 GB it needs a quantized build (an FP8 build by RedHatAI is listed; verify before relying on it). The card's vLLM example uses `--tokenizer_mode mistral --config_format mistral --load_format mistral`.
- Gemma 3: the Gemma license (commercial use is conditional; read its terms for school use). A vLLM issue reports Gemma 3 needing a specific newer `transformers` version, so pin and test your vLLM version before switching.
- Docling: MIT-licensed code, runs entirely locally, recovers table structure (useful for transcripts), and can use Tesseract for OCR. Each model it downloads has its own license. A poor scan is a physical limit; handwriting needs a different approach.

Not checked: any model's quality on your evals (that is what the phase measures), the exact vLLM flags for your version, and whether newer releases exist than the ones I found. Check Hugging Face before you commit. Weights arithmetic only: Gemma 3 12B in bf16 is about 24 GB of weights.

## The loop (you serve the model, Claude measures it)

1. `/phase 7`. Claude builds the profiles, the probe, the parser and the tests.
2. For each candidate: in your own terminal run `./infra/run-vllm.sh <profile>` and wait until it is ready; tell Claude "served <profile>". Claude runs `python3 harness/phase.py check 7 --with-evals --only model_probe,counselor_evals,model_latency`. Each eval record in the report shows which model it measured.
3. Fill in `docs/model-decision.md`. Apply its rule.
4. Try the parser on the synthetic scans, then on at least 10 redacted real transcripts and resumes from the school. Wrong grades mean wrong advice, so the student confirms parsed grades before they count.
5. Attest the manual items and `close 7`. Later phases baseline their counselor evals against the accepted run automatically.

The served name stays `cie-vl` so no backend config changes. It is a legacy name now that the model need not see images.

## How documents flow after this phase

Scan or PDF, then the local parser (Docling with Tesseract, models downloaded ahead of time, no network), then text with tables kept as rows and a confidence per page, then structured course, grade and credit rows with a `needs_review` flag, then the student confirms, and only then can advice use it. A parse the app is unsure of asks for a clearer scan. Documents, page images and parsed text never leave the school's machine and never appear in logs.
