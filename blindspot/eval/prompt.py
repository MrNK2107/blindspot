"""Fixed, versioned prompt template. Its sha256 goes into every cache key."""
from __future__ import annotations

import hashlib

PROMPT_VERSION = "v1"

FORMAT_HINTS = {
    "int": "a single integer, written with digits",
    "yesno": "yes or no",
    "label": "the exact label text as written in the image",
    "set": "the exact label texts, separated by ' | '",
}

TEMPLATE = (
    "You are shown an image of a diagram. Answer the question about it using only what is drawn.\n"
    "\n"
    "Question: {question}\n"
    "\n"
    "Answer format: {hint}.\n"
    "You may reason briefly first. The last line of your reply must be exactly: ANSWER: <answer>"
)

TEMPLATE_SHA = hashlib.sha256((PROMPT_VERSION + "\n" + TEMPLATE).encode("utf-8")).hexdigest()


def build_prompt(task: dict) -> str:
    """Render the fixed template for one task (the question text comes from the task record)."""
    hint = FORMAT_HINTS.get(task.get("answer_type", "label"), FORMAT_HINTS["label"])
    return TEMPLATE.format(question=str(task["question"]).strip(), hint=hint)


def prompt_sha(prompt: str) -> str:
    """sha256 of the rendered prompt, prefixed by the template version."""
    return hashlib.sha256((PROMPT_VERSION + "\n" + prompt).encode("utf-8")).hexdigest()
