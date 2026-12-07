"""Real-model check that a rolled-back prompt cache still answers correctly.

    python scripts/check_cache_rollback.py /path/to/gemma-4-E4B-it-Q4_K_M.gguf

Reads a long prompt, a longer one, then three short ones that each roll the
cache back, with the adapter's own llama.cpp settings. Fails if any answer is
wrong. With ``swa_full=False`` the third answer was "12" for 4+4 (2026-12-07).
"""
import sys
import llama_cpp
from jaeger_agent.adapters.local_llama import _LLAMA_DEFAULTS

llm = llama_cpp.Llama(sys.argv[1], **{**_LLAMA_DEFAULTS, "n_ctx": 32768})
prefix = "<start_of_turn>user\nBackground notes: " + " ".join(f"item{i} is a tool." for i in range(1650))


def ask(tail, question):
    prompt = prefix + tail + f"\n\nIgnore the notes. {question}<end_of_turn>\n<start_of_turn>model\n"
    tokens = llm.tokenize(prompt.encode(), special=True)
    text = llm.create_completion(prompt=tokens, max_tokens=24, temperature=0)["choices"][0]["text"]
    return text.replace("<end_of_turn>", "").strip()


answers = [ask("", "What is 2+2? Reply with the number only."),
           ask(" " + " ".join(f"web{i} result text." for i in range(350)), "What is 3+3? Reply with the number only."),
           ask("", "What is 4+4? Reply with the number only."),
           ask("", "What is the capital of France? One word."),
           ask("", "What is 5+5? Reply with the number only.")]
print(answers)
assert answers == ["4", "6", "8", "Paris", "10"], answers
