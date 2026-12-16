FROM ghcr.io/ggml-org/llama.cpp:server
EXPOSE 8080
CMD ["-m", "/models/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf", "--alias", "invoice-extractor", "--host", "0.0.0.0", "--port", "8080", "-c", "16384", "-t", "6", "-np", "1"]
