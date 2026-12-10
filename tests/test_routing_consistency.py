"""Paraphrase consistency (JaegerAI jaeger_evals/consistency.py), as a
model-free test of the router: that is all it ever measured."""

from __future__ import annotations

import pytest

from jaeger_agent.skill_registry.toolset_routing import route

# 20 everyday asks x 3 phrasings: each phrasing must route to the same
# toolset first, or the same ask would get different tools by wording.
PARAPHRASES: dict[str, tuple[str, tuple[str, str, str]]] = {
    "weather": ("web", ("what's the weather like in Paris", "will it rain tomorrow in Seattle",
                        "give me the forecast for Boston")),
    "delete_file": ("files", ("delete notes.txt", "remove the file draft.md", "get rid of old.log")),
    "list_files": ("files", ("list the workspace", "what's in my workspace folder",
                             "show me the files in this directory")),
    "host_health": ("diagnostics", ("how much disk space is left", "what's the cpu load right now",
                                    "run a self check")),
    "speak": ("media", ("read this out loud", "say hello in your voice", "speak the summary")),
    "image": ("media", ("generate an image of a cat", "draw me a sunset", "make a picture of a robot")),
    "schedule": ("scheduling", ("schedule a daily summary at 9am", "every morning at 8 tell me the news",
                                "set up a cron job for backups")),
    "shell": ("code", ("run ls in the terminal", "open a shell and check git status",
                       "run this bash command")),
    "credentials": ("credentials", ("list my stored credentials", "save my OpenAI API key",
                                    "what passwords do you have stored")),
    "mac_settings": ("system_control", ("turn on dark mode", "set the volume to 30%",
                                        "turn on do not disturb")),
    "music": ("media_control", ("pause the music", "skip this song", "what's playing on Spotify")),
    "calendar": ("calendar", ("what's on my calendar today", "add an event for Friday at noon",
                              "do I have any appointments tomorrow")),
    "reminders": ("reminders", ("remind me to call the plumber", "add milk to my reminders",
                                "show my reminders")),
    "email": ("email", ("check my email", "any unread mail?", "send an email to Sam")),
    "clipboard": ("clipboard", ("what's on my clipboard", "copy this to the clipboard",
                                "paste what I copied")),
    "skills": ("skills", ("reload your skills", "add this to the deep think queue",
                          "reflect on how that task went")),
    "background": ("background", ("run the build in the background", "start a long-running job",
                                  "open the website example.com")),
    "past_chats": ("sessions", ("search our past conversations for the dentist",
                                "what did we talk about yesterday", "find the earlier chat about taxes")),
    "ocr": ("ocr", ("extract the text from this pdf", "ocr this screenshot",
                    "read the text in this image")),
    "browser": ("computer_use", ("open the browser and go to github", "click the submit button",
                                 "fill out the form on that page")),
}


def test_paraphrases_route_to_the_same_toolset():
    assert len(PARAPHRASES) == 20
    wrong = {ask: [(p, route(p)) for p in phrasings if route(p)[:1] != [group]]
             for ask, (group, phrasings) in PARAPHRASES.items()}
    wrong = {ask: w for ask, w in wrong.items() if w}
    assert wrong == {}, f"{len(wrong)}/20 asks route differently by wording: {wrong}"


@pytest.mark.parametrize("chat", ["tell me a joke", "how are you today?",
                                  "what's the capital of France", "what time is it"])
def test_plain_chat_opens_nothing(chat):
    assert route(chat) == []
