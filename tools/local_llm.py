#!/usr/bin/env python3
"""Run a chat model from a local folder: prompt on stdin, answer on stdout. Optional helper for
rmrestart_explain.py --llm-cmd; needs Python packages torch and transformers. Nothing leaves this machine.

Usage: python3 tools/local_llm.py MODEL_DIR < prompt.txt
Tested with Qwen2.5-1.5B-Instruct (Apache-2.0), downloaded once from Hugging Face. Greedy decoding,
so the same prompt gives the same answer.
"""
import sys

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


def main():
    if len(sys.argv) != 2:
        print("usage: local_llm.py MODEL_DIR < prompt", file=sys.stderr)
        return 2
    tok = AutoTokenizer.from_pretrained(sys.argv[1])
    dev = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
    model = AutoModelForCausalLM.from_pretrained(sys.argv[1], torch_dtype=torch.float32 if dev == "cpu" else torch.float16).to(dev)
    model.eval()
    msgs = [{"role": "user", "content": sys.stdin.read()}]
    text = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    inputs = tok(text, return_tensors="pt").to(dev)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=160, do_sample=False)
    print(tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
