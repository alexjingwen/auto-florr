set -eu
M="$HOME/models/qwen4-35b-a3b"
echo $$ >emb.pid
exec nice -n 10 "$HOME/.local/ollama-qwen4/bin/llama-server" -m "$M"/Qwen4*00001*.gguf --alias qwen4-35b-a3b --host 127.0.0.1 --port 11454 --embeddings --pooling last --embd-normalize -1 -c 4096 -np 1 -fa on -b 1024 -ub 1024 --jinja --no-webui --no-warmup --sleep-idle-seconds 180
