CIE Model Serving Baseline

Hardware
- GPU: NVIDIA A100-SXM4-40GB
- VRAM: 40960 MiB
- CPU: 32 cores
- RAM: 115 GiB

Serving
- vLLM: 0.28.0
- Model: Qwen/Qwen2.5-VL-32B-Instruct-AWQ
- Served name: cie-vl
- Context length: 16384
- GPU memory utilization: 0.88

Observed
- vLLM GPU allocation: ~35.1 GB
- Text inference: PASS
- Image inference: PASS
- OpenAI-compatible endpoint: PASS
- CUDA OOM: No

Serving a candidate
- List profiles: ./infra/run-vllm.sh (no argument prints usage and the names in infra/models/)
- Preview the command: DRY_RUN=1 ./infra/run-vllm.sh <profile>
- Serve: ./infra/run-vllm.sh <profile>  (stop the running vLLM container first; one model at a time on the 40 GB card)
- Gemma is gated: accept its conditions on Hugging Face and export HF_TOKEN before serving
- Profiles use vllm/vllm-openai:latest unless vllm_image is set; pinning it is a deep-dive item
- The measurements above are for the Qwen profile and are unchanged
