"""Heuristische Stärken-Einschätzung je Modell – als Hilfe zur Vorauswahl.

WICHTIG: Das ist eine Einschätzung aus Name/Familie/Größe, KEINE Messung. Die Oberfläche kennzeichnet
das entsprechend. Für echte Kennzahlen dienen die Modellstatistiken (Aufrufe, Dauer, Tokens).
"""
from __future__ import annotations


def model_strengths(name: str, family: str | None, size_bytes: int,
                    parameter_size: str | None = None) -> list[str]:
    n = (name or "").lower()
    tags: list[str] = []

    def add(t: str):
        if t not in tags:
            tags.append(t)

    if any(k in n for k in ("coder", "code", "starcoder", "codestral", "codegemma")):
        add("Code")
    if any(k in n for k in ("r1", "reason", "think", "qwq", "deepseek-r", "marco-o1", "o1")):
        add("Reasoning")
    if any(k in n for k in ("qwen3", "qwen2.5", "llama3", "llama-3", "mistral", "mixtral", "hermes",
                            "command-r", "firefunction", "instruct", "gpt-oss")):
        add("Tool-Calling")
    if any(k in n for k in ("vision", "-vl", "llava", "moondream", "minicpm-v")):
        add("Vision")
    if any(k in n for k in ("moe", "a3b", "mixtral", "-a3", "-a1")):
        add("MoE (effizient)")
    if any(k in n for k in ("uncensored", "abliterate", "dolphin")):
        add("Ungefiltert")

    gb = (size_bytes or 0) / 1e9
    if 0 < gb <= 6:
        add("Schnell")
    if gb >= 18:
        add("Stark")

    if not tags:
        add("Allrounder")
    return tags
