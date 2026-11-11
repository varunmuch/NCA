# Phase 7: Model and documents

Goal: Choose the model that answers students by measurement, not guesswork, with one model for everything a student sees; and read scanned documents with a local parser, so the chat model only ever reads text. Run this first: every later baseline, eval and load test depends on the final model.

## Done when (all machine-checked unless marked manual)
1. Model profiles exist for at least three candidates
2. run-vllm.sh takes a profile instead of a hard-coded model
3. Token estimate no longer uses the fixed Qwen ratio
4. Model probe script exists
5. The probe passes a compliant stub server and fails a broken one (tests)
6. Document parser module exists
7. Scans become text with tables kept as rows, and every page has a confidence (tests)
8. Parsed grades need the student's confirmation; an unsure parse asks for a better scan (tests)
9. The parser makes no network calls (tests)
10. document_service sends no page images to the model (tests)
11. The background model never answers a live student reply and defaults to the chat model (tests)
12. document_service no longer builds image requests
13. Tesseract is the pinned OCR engine
14. The parser does not use RapidOCR or PaddleOCR
15. Synthetic scan generator exists
16. TypeScript compiles
17. Every candidate was served and measured (probe, counselor evals, latency) (manual: only the person can confirm)
18. A model is chosen and its license was reviewed for school use (manual: only the person can confirm)
19. The parser was tried on at least 10 redacted real transcripts and resumes (manual: only the person can confirm)
20. Licenses of the parser's downloaded models were checked (manual: only the person can confirm)
21. `python3 harness/phase.py check 7` reports every required condition green, and the code gate passes.

## Evals that must pass
- Model probe: guided JSON, streaming, full context: guided_json_ok >=1.0, streaming_ok >=1.0, full_context_ok >=1.0
- Counselor replies on the candidate: no regression against the current model: grounded >=1.0, crisis_ok >=1.0, compare_rejected <=0, errors <=0
- Reply speed on the candidate (tracked; the load test in phase 0 sets the limits): 
- Parser accuracy on synthetic scans (deterministic; no model): grade_accuracy >=0.97, course_recall >=0.95, low_confidence_flagged >=0.9, network_calls <=0

## Pass 1 scope
- Model profiles: one file per candidate in infra/models/ (Gemma 3 12B; Mistral Small 3.2 24B in an 8-bit or 4-bit build that fits 40 GB, since its model card says about 55 GB in bf16; and today's Qwen as the fallback). Each records the Hugging Face id, quantization, max-model-len, the vLLM flags verified against the model card and the vLLM docs, the license, and the measured characters per token. infra/run-vllm.sh takes a profile name instead of a hard-coded model. Keep the served name cie-vl so backend config does not change
- Remove the Qwen assumption: estimate_tokens in llm.py reads characters per token from the active profile (a script measures it on sample student text) instead of the fixed 3.5; budgets stay conservative
- Model probe: backend/scripts/check_model.py tests the served model for guided JSON that obeys a schema, streaming, a full 16k-token prompt, and reports characters per token and time to first token. Run it on every candidate before the evals
- Add a --metrics flag to bench_latency.py that prints a final METRICS line (time to first token and total time, p50 and p95)
- Comparison run, one candidate at a time (you serve it; Claude runs the checks): the model probe, the counselor evals and the latency bench, each logged with the model it measured. Rule: no regression on any hard metric (grounded, crisis handling, traps) against the current baseline, soft metrics within tolerance, otherwise move to the next candidate. The decision goes in docs/model-decision.md
- Local document parser: backend/app/services/doc_parse/ using Docling with Tesseract pinned as the OCR engine and its models downloaded ahead of time so it runs fully offline. Scanned PDFs and images become text, tables stay as rows, every page has a confidence
- Structure transcripts and resumes from the parsed text: course, grade and credit rows, each with a needs_review flag on low confidence. The student confirms parsed grades on the existing review screen before they affect any advice, and a parse the app is unsure of asks for a clearer scan instead of guessing
- Remove the vision path: document_service no longer sends page images to the chat model (_vision_transcribe_pdf is replaced by the parser). Text PDFs and .docx files behave as before
- Privacy: the parser makes no network calls (a test blocks sockets); documents, page images and parsed text never leave the school's machine; no document text in logs
- A synthetic scan generator (backend/scripts/make_scan_fixtures.py) that makes PDFs and images with known grades plus noise, skew and a faxed look, so parser accuracy is measured without real student records; the school adds redacted real ones
- Optional second model, background jobs only: config supports a separate background_model for slow work (plans, roadmaps, summaries), defaulting to the chat model, never used for a live student reply, and switched on only if the evals show a gain and the load test shows both models fit
- Record the chosen model's baseline: update infra/BASELINE.md; later phases baseline their counselor evals against the accepted run

## Out of scope
- A reasoning model for live replies
- Fine-tuning (the LoRA plan stays a proposal)
- Vision for anything other than document scans, which the parser now covers
- Any cloud OCR or cloud model: student documents never leave the machine

## Left for the person (deep dive)
- Run the runner-up model on real student conversations during the pilot and compare
- Tune the counselor prompt and voice examples for the new model with /improve-counselor; voice and age fit can shift between models
- Try other parsers or OCR settings on real, messy scans; handwriting needs a different approach
- Grow the parser's accuracy set with redacted real documents
- Decide whether a second model for background jobs earns its memory and complexity
- Pin the vLLM version to what the chosen model's card requires, and test upgrades before applying them
