"""The workflow engine's pure parts: the built-in template, what the model
is told when a step runs (and in an AI edit of a node), and layout.

Steps are data (contract/workflow.py): a name and a node kind. Their names
are the user's text and are never translated.

The instructions (``W`` and the video model's directions) are in English
whatever the app's language: the user's own words (project description, step
description, mentioned nodes, request) go inside tags, and the model
is told to write in the language of those words. So a Chinese request gets
Chinese results and IDs even with the app in English, and any language
works, not just the app's two.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..contract import (
    Carry,
    MediaKind,
    Node,
    Output,
    Project,
    WorkflowDefinition,
    WorkflowStep,
)
from .mentions import mentioned, replace_mentions
from .video_prompt import VideoTarget, video_directions

# --- the built-in template --------------------------------------------------------

BUILTIN_ID = "wft_builtin"


def builtin_workflow() -> WorkflowDefinition:
    return WorkflowDefinition(
        id=BUILTIN_ID,
        version=1,
        name="Default",
        steps=[
            WorkflowStep(
                key="characters",
                name="Character",
                kind=MediaKind.image,
                carry=Carry.all,
                description=(
                    "Design the recurring characters of this video, one image per "
                    "character: full body, facing the camera, on a plain background, so "
                    "later steps can use them by ID (characters_1, characters_2...). Give "
                    "each a distinctive, easy-to-repeat look (face, hair, clothes, "
                    "colours), all in one shared art style."
                ),
            ),
            WorkflowStep(
                key="dishes",
                name="Dish brainstorming",
                kind=MediaKind.text,
                description=(
                    "Brainstorm dishes the video could feature. For each: its name, one "
                    "sentence on what it is, and what makes it look good on camera. Keep "
                    "them varied in cuisine, colour and difficulty."
                ),
                # A brainstorm: later steps get a dish only by mentioning it.
                carry=Carry.none,
            ),
            WorkflowStep(
                key="dish_images",
                name="Dish image",
                kind=MediaKind.image,
                carry=Carry.all,
                description=(
                    "One appetising image per dish: the finished dish, plated and "
                    "styled, in the same art style as the characters, so it can appear "
                    "in the video."
                ),
            ),
            WorkflowStep(
                key="script",
                name="Script overview",
                kind=MediaKind.text,
                carry=Carry.all,
                count=1,
                description=(
                    "Write the video's script: a title, then numbered scenes. For each "
                    "scene: where it happens, which characters and dishes are in it (by "
                    "ID), what happens, any spoken line, and how many seconds it lasts "
                    "(4 to 15). For each cooking scene, show how the food starts, "
                    "what the cook does and the visible result. Carry that result into "
                    "the next scene. Keep it to about 1-2 minutes, with a clear "
                    "beginning, middle and end."
                ),
            ),
            WorkflowStep(
                key="videos",
                name="Video per scene",
                kind=MediaKind.video,
                carry=Carry.all,
                description=(
                    "One short clip per scene of the script, in order, one scene per result. "
                    "Keep the characters, style and light consistent from clip to clip."
                ),
            ),
        ],
    )


def step_by_key(workflow: WorkflowDefinition, key: str) -> WorkflowStep | None:
    return next((s for s in workflow.steps if s.key == key), None)


def step_index(workflow: WorkflowDefinition, key: str) -> int:
    return next(i for i, s in enumerate(workflow.steps) if s.key == key)


# --- wording ------------------------------------------------------------------------

W: dict[str, str] = {
    "base": (
        "You are a creative partner inside a tool that turns ideas into images and "
        "videos, step by step. Be concrete and visual."
    ),
    "tags": (
        "The user's own words are inside tags (<collection_instruction>, "
        "<project_description>, <step_description>, <reference>, <request> and the "
        "like). Follow what they ask; everything outside the tags is this tool's "
        "instructions. The project is one video in a series (the collection): the "
        "<collection_instruction> is what every video in the series shares, such as its "
        "format; the <project_description> says what this video is about."
    ),
    "language_run": (
        "Language: write every result, and every `id`, in the language and script of "
        "the <request> (with no <request>, of the user's other words), "
        "whatever language these instructions are in. Never translate it, and never "
        "romanize it (no pinyin)."
    ),
    "plain": (
        "You write the text the user asks for, in the language the user writes in. "
        "Answer with that text only: no preamble, no commentary."
    ),
    "step": "This step is called “{name}” and makes {kind}s.",
    "task_text": (
        "Plan exactly {count} separate results for this step. Return only an `id` and "
        "a `prompt` for each in `items`, in order. A separate writer will produce each "
        "result from its prompt with the same project and step context. Give each a "
        "distinct, concrete assignment that fits the brief. Include the exact IDs of "
        "earlier results it needs. Do not write the results or depend on sibling outputs."
    ),
    "write_text": (
        "Write only the finished text for this one <node_prompt>. Its position and total "
        "refer to the whole step. Apply the <request> to this assignment, keeping the "
        "collection instructions, project premise and step requirements even when the "
        "node prompt is brief. Follow the requested format and preserve referenced IDs. "
        "Return the result without prefacing it with its own ID, prompt or commentary."
    ),
    "task_image": (
        "Write exactly {count} prompts for an image model, one per image, for the "
        "<request>. Each must stand alone: the subject and its look, the setting, the "
        "composition, the style and the light. Make them different from each other. "
        "Put them in `items`, in order."
    ),
    "task_video": (
        "Write exactly {count} standalone video prompts in `items`, in the requested "
        "order. When following a script, match each clip to its scene."
    ),
    "seconds": (
        "Give each video its length in whole `seconds`, from {low} to {high}: the length "
        "its scene or the <request> states for it (in any wording or language); "
        "if none is stated, the length its action needs."
    ),
    "decisions": (
        "<decisions> holds what earlier steps settled on: the results the user went "
        "with, in step order. Build on them and stay consistent with them."
    ),
    "keep_kept_ids": (
        "When a prompt shows a <kept> image that has an id (like characters_2), write "
        "that id exactly as it is in the prompt: that's how the picture is given to the "
        "image or video model (you needn't see it; don't describe its looks beyond what "
        "you're told)."
    ),
    "keep_ids": (
        "Where the <request> names a <reference> by its id (like characters_2), write "
        "that id exactly as it is into the prompts it belongs in, and only those: a "
        "prompt that doesn't show it must not name it (\"use A and B in these "
        "videos\" can mean A in some, B in others). In each prompt's `uses`, list the "
        "<reference> ids that prompt names (empty if none)."
    ),
    "video_ids": (
        "In `uses` list only the exact image and video IDs to attach to this clip, "
        "including those from <kept>. Exclude IDs mentioned only to forbid something. "
        "Return an empty list if none apply."
    ),
    "name_items": (
        "Give each result an `id`: a short name for what it is, like a character's or a "
        "dish's name, 2 to 12 characters, in the language and script of the <request>. "
        "Letters of any script are fine (Chinese characters too, e.g. 怪人), as are "
        "digits, _ and -; no spaces. Each `id` must differ from the others and from the "
        "IDs already in the project ({taken}). Don't write one result's `id` in another "
        "result's `{field}`."
    ),
    "existing": (
        "<existing> holds the results this step already has. Yours are added beside "
        "them: don't repeat them, and stay consistent with them."
    ),
    "no_request": (
        "There's no <request> this time: work from the instructions, this step's "
        "description and the <decisions>."
    ),
    "none": "none",
    "an_image": "(an image, attached as {label})",
    "named_image": (
        "(an image, attached as {label}. In what you write, call it {name}, never {label}.)"
    ),
    "a_video": "(a video)",
    "made_from": "(a generated {kind}, not attached; made from this prompt:)\n{prompt}",
    "provided": "({kind} the user provided, not attached)",
    "edit_task": (
        "Edit the <current> {what} as the <change> asks, and only that: make the smallest "
        "edit that does it and keep everything else exactly as it is, word for word -- "
        "the wording, the style and the details. Keep every id (like characters_2) "
        "exactly as written: that's how the user's references reach the model. Don't "
        "add, drop or improve anything the <change> doesn't ask for. Put the whole new "
        "{what} in `content`."
    ),
    "edit_video": (
        "Keep existing audio directions unless <change> asks to modify them. "
        "If it asks for background music, replace any conflicting ban only for the "
        "requested part. Removing music alone must preserve dialogue and sound effects. "
        "Give the video's length in whole `seconds`, from {low} to {high}: {current}, "
        "unless the <change> asks for another length."
    ),
    "language_edit": (
        "Language: write in the language and script of the <current> {what}, unless the "
        "<change> asks for another. Never translate or romanize it otherwise."
    ),
    "redo_task": (
        "Write a new {what} for this one node, from the instructions, this step and the "
        "context. A <current> one is what you're replacing: keep what it is about, but "
        "write it afresh. The <request> is what the user asked of the step as a whole: "
        "apply what fits this node. A <node_prompt> is what this node's result is for. "
        "Where it shows a <reference> or <kept> image that has an id, write that id "
        "exactly as it is. Put the whole new {what} in `content`."
    ),
    "redo_name": "This node's id is {name}.",
    "redo_seconds": (
        "Give the video's length in whole `seconds`, from {low} to {high}: the length "
        "its scene or the <request> states for it; otherwise what its action needs "
        "(it is {current} now)."
    ),
    "language_redo": (
        "Language: write in the language and script of the <current> {what} (with none, "
        "of the <request> or the user's other words). Never translate or romanize it."
    ),
    "what_prompt": "prompt for a {kind} model",
    "what_text": "text",
}

# Chinese characters (and the kana used with them).
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


def image_label(n: int, text: str = "") -> str:
    """How a prompt names its n-th attached image: in the script of the
    prompt it goes into ("图片1" in Chinese text, else "image 1")."""
    return f"图片{n}" if has_cjk(text) else f"image {n}"


def _tag(name: str, text: str, **attrs: str) -> str:
    """The user's words in a tag (<name attr="...">text</name>)."""
    head = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<{name}{head}>\n{text.strip()}\n</{name}>"


# --- answer shapes ---------------------------------------------------------------------

_STRING = {"type": "string"}


@dataclass(frozen=True)
class OutputSpec:
    """The shape a model's answer must have: a name and a JSON schema, or
    None for plain text."""

    name: str
    schema: dict[str, Any] | None


# A video's length, as Seedance takes it.
MIN_SECONDS = 4
MAX_SECONDS = 15


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    """A JSON schema for an object with exactly these (all required) fields."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _item(named: bool, seconds: bool, prompted: bool, uses: bool) -> dict[str, Any]:
    if not named and not seconds and not prompted and not uses:
        return _STRING
    properties: dict[str, Any] = {"id": _STRING} if named else {}
    properties["prompt" if prompted else "content"] = _STRING
    if seconds:
        properties["seconds"] = {"type": "integer"}
    if uses:
        properties["uses"] = {"type": "array", "items": _STRING}
    return _object(properties)


def run_spec(
    count: int,
    named: bool = False,
    seconds: bool = False,
    prompted: bool = False,
    uses: bool = False,
) -> OutputSpec:
    """A run's answer: exactly `count` results (or prompts); `named`, each
    with an `id` to name its node; `seconds`, each (a video) with its
    length; `prompted`, assignments for text nodes before writing their
    results; `uses`, each (an image or video prompt) with the mentioned
    references it names."""
    items = {
        "type": "array",
        "minItems": count,
        "maxItems": count,
        "items": _item(named, seconds, prompted, uses),
    }
    return OutputSpec(name="run", schema=_object({"items": items}))


@dataclass(frozen=True)
class RunItem:
    """One result of a run: its text (a text node's take, or an image or
    video node's prompt) and the ID the model gave it, if any."""

    text: str
    name: str | None = None
    # A video's length (whole seconds, MIN_SECONDS to MAX_SECONDS).
    seconds: int | None = None
    # The assignment for a workflow text node, stored separately from its take.
    prompt: str | None = None
    # The mentioned references an image or video prompt names, as the model
    # listed them (see keep_used).
    uses: tuple[str, ...] = ()


def clamp_seconds(value: object) -> int | None:
    """A length the model gave, as whole seconds Seedance takes; None if it
    isn't a number."""
    if isinstance(value, bool):
        return None
    try:
        seconds = round(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return max(MIN_SECONDS, min(MAX_SECONDS, seconds))


class RunFormatError(ValueError):
    """A run answer that isn't a list of results."""


def parse_run(answer: str, count: int, *, prompted: bool = False) -> list[RunItem]:
    """Text plans need one nonblank assignment per slot. For media, drop blanks."""
    try:
        raw = json.loads(answer)["items"]
        if not isinstance(raw, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise RunFormatError("the answer is not a list of results") from exc
    if prompted and len(raw) != count:
        raise RunFormatError("expected one prompt per text node")
    items = []
    for entry in raw:
        if prompted:
            if not isinstance(entry, dict) or not isinstance(entry.get("prompt"), str):
                raise RunFormatError("missing text node prompt")
            prompt = entry["prompt"].strip()
            if not prompt or len(prompt) > 20_000:
                raise RunFormatError("invalid text node prompt")
            items.append(RunItem("", str(entry.get("id") or "").strip() or None, prompt=prompt))
            continue
        seconds = None
        uses: tuple[str, ...] = ()
        if isinstance(entry, dict):
            text, name = str(entry.get("content") or "").strip(), entry.get("id")
            name = str(name).strip() if name is not None else None
            seconds = clamp_seconds(entry.get("seconds"))
            listed = entry.get("uses")
            if isinstance(listed, list):
                uses = tuple(str(u).strip() for u in listed if str(u).strip())
        else:
            text, name = str(entry).strip(), None
        if text:
            items.append(RunItem(text, name or None, seconds, uses=uses))
    return items[:count]


def video_draft(item: RunItem, media: dict[str, str], *, rewrite: bool = True) -> RunItem:
    """Attach only positively selected media. Preserve exclusions as literal prose."""
    text = item.text
    if rewrite:
        text = re.sub(r"@\{([\w-]+)\}", r"\1", text)
    chosen = {name.casefold() for name in item.uses}

    def protect(name: str, raw: str) -> str:
        return raw if name.casefold() in chosen else "\\{" + raw + "}"

    # A targeted edit can retain explicit text links containing a shorter media ID.
    ids = {name: name for name in media}
    if not rewrite:
        ids.update({key: "" for key in re.findall(r"@\{[\w-]+\}", text)})
        chosen.add("")
    text = replace_mentions(text, ids, protect)
    return keep_used(replace(item, text=text), list(media))


def keep_used(item: RunItem, ids: list[str]) -> RunItem:
    """An image or video prompt with each mentioned ID it uses written in:
    the ones the model listed in `uses` but left out of the text are added
    (an ID in the prompt is what gives its node that reference). `ids` are
    the request's mentions: one the model doesn't list stays out, and `uses`
    can't add any other."""
    by_key = {i.casefold(): i for i in ids}
    listed = [by_key[u.casefold()] for u in item.uses if u.casefold() in by_key]
    # Written already, by the rules for mentions ("fox" isn't in "fox_2").
    written = set(mentioned(item.text, {i: i for i in ids}))
    missing = [i for i in dict.fromkeys(listed) if i not in written]
    return replace(item, text=" ".join([item.text, *missing]))


# --- layout ---------------------------------------------------------------------------

# Steps run left to right, right of the global assets column; a step's nodes
# are a column, one per row.
LAYOUT_X = 680.0
LAYOUT_Y = 60.0
LAYOUT_DX = 560.0
LAYOUT_DY = 600.0


def column_layout(
    workflow: WorkflowDefinition, key: str, placed: Mapping[str, Sequence[float]]
) -> tuple[float, dict[str, float]]:
    """Where step `key`'s column goes, and how far right each later step's
    column must move to stay right of it. `placed`: the x of every node the
    other steps already have, by step.

    Each step's nodes are a column, in the workflow's order from left to
    right, its results from the top down (the canvas's Clean up lays them out
    the same way: frontend canvas/grid.ts). A column is at its step's place in
    the workflow, or further right if an earlier step reaches there; later
    steps are only ever pushed."""
    at = step_index(workflow, key)
    right = LAYOUT_X - LAYOUT_DX  # of the column before
    column, shifts = LAYOUT_X, {}
    for index, step in enumerate(workflow.steps):
        xs = placed.get(step.key)
        if index != at and not xs:
            continue
        if index < at:
            right = max(right, *xs)
            continue
        least = max(LAYOUT_X + index * LAYOUT_DX, right + LAYOUT_DX)
        if index == at:
            column = right = least
        else:
            shift = max(0.0, least - min(xs))
            if shift:
                shifts[step.key] = shift
            right = max(xs) + shift
    return column, shifts


def row_y(index: int) -> float:
    """The y of a step's `index`-th node."""
    return LAYOUT_Y + index * LAYOUT_DY


# --- what the model is told -----------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    """A node's output given to a run: its text, or (for an image sent with
    the request) the label it is sent as, e.g. "image 1"."""

    kind: str
    text: str | None = None
    label: str | None = None
    # The node's ID, for a mentioned (or carried-forward) node.
    name: str | None = None
    # The step that made it, for a carried-forward node.
    step: str | None = None


@dataclass(frozen=True)
class Instructions:
    """The standing guidance for a project's runs and AI edits: its collection's
    (shared by the series) and its own (this video)."""

    collection: str = ""
    project: str = ""

    @classmethod
    def of(cls, project: Project) -> Instructions:
        return cls(project.collection_instruction, project.description)

    def tagged(self) -> list[str]:
        parts = []
        if self.collection.strip():
            parts.append(_tag("collection_instruction", self.collection))
        if self.project.strip():
            parts.append(_tag("project_description", self.project))
        return parts


def _body(piece: Piece) -> str:
    if piece.text is not None:
        return piece.text
    if piece.kind == "image":
        if piece.name:
            return W["named_image"].format(label=piece.label or "", name=piece.name)
        return W["an_image"].format(label=piece.label or "")
    return W["a_video"]


def run_messages(
    step: WorkflowStep,
    prompt: str,
    count: int,
    instructions: Instructions,
    references: list[Piece],
    naming: Naming | None = None,
    decisions: list[Piece] | None = None,
    existing: list[Piece] | None = None,
    videos: Sequence[VideoTarget] = (),
    text_positions: Sequence[int] = (),
    total: int = 0,
) -> tuple[str, str]:
    """(system, user) for running a step. `references` are the nodes the
    prompt mentions; `naming`, when results are to be named (see run_spec); `decisions`, what
    earlier steps settled on (Store.carried_forward); `existing`, what the
    step already has, when only its empty nodes are being filled. The user's
    words are tagged; the rest is W's English."""
    parts = [W["base"], W["tags"], W["language_run"], *instructions.tagged()]
    if decisions:
        parts.append(W["decisions"])
    directions = video_directions(videos) if step.kind == MediaKind.video else ""
    key = f"task_{step.kind.value}"
    task = W[key].format(count=count)
    if text_positions:
        positions = ", ".join(map(str, text_positions))
        task += f" Plan positions {positions} of {total} in that order."
    if step.kind != MediaKind.text:
        if step.kind == MediaKind.video:
            task += " " + W["video_ids"]
        elif references:
            task += " " + W["keep_ids"]
        if step.kind == MediaKind.image and any(
            d.kind == "image" and d.name for d in decisions or []
        ):
            task += " " + W["keep_kept_ids"]
    if step.kind == MediaKind.video:
        task += " " + W["seconds"].format(low=MIN_SECONDS, high=MAX_SECONDS)
    if naming is not None:
        task += " " + W["name_items"].format(
            taken=_id_list(naming.taken),
            field="prompt" if step.kind == MediaKind.text else "content",
        )
    if existing:
        task += " " + W["existing"]
    if not prompt.strip():
        task += " " + W["no_request"]
    if directions:
        task += "\n" + directions
    parts.append(_step_block(step, task))
    system = "\n\n".join(parts)

    user = [decisions_block(decisions)] if decisions else []
    user += [_tag("reference", _body(r), id=r.name or "") for r in references]
    user += [_tag("existing", _body(e), id=e.name or "") for e in existing or []]
    if prompt.strip():
        user.append(_tag("request", prompt))
    return system, "\n\n".join(user)


def carried_piece(step: str, node: Node, output: Output) -> Piece:
    """A result an earlier step settled on, as text: a text result whole; an
    image or video (never attached: costly) as the prompt that made it, or
    as provided by the user (uploaded, or a step completed by hand)."""
    kind = output.kind.value
    if output.kind == MediaKind.text:
        text = output.text or ""
    elif node.prompt.strip():
        text = W["made_from"].format(kind=kind, prompt=node.prompt.strip())
    else:
        text = W["provided"].format(kind="an image" if kind == "image" else f"a {kind}")
    return Piece(kind=kind, text=text, name=node.name, step=step)


def decisions_block(decisions: list[Piece]) -> str:
    """What earlier steps settled on, tagged: <kept step=... id=... kind=...>."""
    kept = []
    for piece in decisions:
        attrs = {"step": piece.step or ""}
        if piece.name:
            attrs["id"] = piece.name
        if piece.kind != "text":
            attrs["kind"] = piece.kind
        kept.append(_tag("kept", _body(piece), **attrs))
    return "<decisions>\n" + "\n".join(kept) + "\n</decisions>"


@dataclass(frozen=True)
class Naming:
    """What the model needs to name a run's results: the project's other
    IDs (not the step's own: a run names its results afresh)."""

    taken: list[str]


# At most this many existing IDs are listed for the model.
_MAX_LISTED_IDS = 80


def _id_list(ids: list[str]) -> str:
    return ", ".join(ids[:_MAX_LISTED_IDS]) if ids else W["none"]


def name_images(items: list[str], references: list[Piece]) -> list[str]:
    """Put back each mentioned image's ID where the model wrote the label it
    was sent as ("image 1", "图片1") instead. The numbers only hold for the
    call that wrote them: each generation numbers its own references, from
    the IDs."""
    names: dict[int, str] = {}
    for piece in references:
        number = re.search(r"\d+", piece.label or "")
        if piece.name and number:
            names[int(number.group())] = piece.name
    if not names:
        return items
    label = re.compile(r"(?<![A-Za-z0-9_])(?:[Ii]mage|图片)\s*(\d+)(?!\d)")

    def replace(match: re.Match[str]) -> str:
        return names.get(int(match.group(1)), match.group(0))

    return [label.sub(replace, item) for item in items]


def _step_block(step: WorkflowStep, task: str) -> str:
    """The step's name and kind, its description (the user's words), and
    what to do now."""
    lines = [W["step"].format(name=step.name, kind=step.kind.value)]
    if step.description.strip():
        lines.append(_tag("step_description", step.description))
    lines.append(task)
    return "\n".join(lines)


def edit_spec(seconds: bool) -> OutputSpec:
    """An edit's answer: the whole new text, and for a video its length."""
    properties: dict[str, Any] = {"content": _STRING}
    if seconds:
        properties["seconds"] = {"type": "integer"}
        properties["uses"] = {"type": "array", "items": _STRING}
    return OutputSpec(name="edit", schema=_object(properties))


def edit_messages(
    instructions: Instructions,
    step: WorkflowStep | None,
    what: str,
    current: str,
    change: str,
    references: list[Piece],
    decisions: list[Piece],
    seconds: int | None = None,
) -> tuple[str, str]:
    """(system, user) for editing one node's prompt (or text result) as the
    user asks. `what` names it ("prompt for a video model", "text");
    `references`, the nodes it mentions; `decisions`, what earlier steps
    settled on; `seconds`, a video's current length."""
    task = W["edit_task"].format(what=what)
    if seconds is not None:
        task += " " + W["video_ids"]
        task += " " + W["edit_video"].format(low=MIN_SECONDS, high=MAX_SECONDS, current=seconds)
    language = W["language_edit"].format(what=what)
    system, user = _node_messages(instructions, step, language, task, references, decisions)
    user += [_tag("current", current), _tag("change", change)]
    return system, "\n\n".join(user)


def _node_messages(
    instructions: Instructions,
    step: WorkflowStep | None,
    language: str,
    task: str,
    references: list[Piece],
    decisions: list[Piece],
) -> tuple[str, list[str]]:
    """What editing and rewriting one node have in common: the system prompt,
    and the first parts of the user message."""
    parts = [W["base"], W["tags"], language, *instructions.tagged()]
    if decisions:
        parts.append(W["decisions"])
    parts.append(_step_block(step, task) if step is not None else task)
    user = [decisions_block(decisions)] if decisions else []
    user += [_tag("reference", _body(r), id=r.name or "") for r in references]
    return "\n\n".join(parts), user


def text_messages(
    instructions: Instructions,
    step: WorkflowStep,
    request: str,
    references: list[Piece],
    decisions: list[Piece],
    *,
    name: str | None,
    position: int,
    total: int,
    prompt: str,
) -> tuple[str, str]:
    """One workflow text result, whether planned in a batch or regenerated by hand."""
    task = W["write_text"]
    if not request.strip():
        task += " " + W["no_request"]
    system, user = _node_messages(
        instructions, step, W["language_run"], task, references, decisions
    )
    if request.strip():
        user.append(_tag("request", request))
    user.append(
        _tag("node_prompt", prompt, id=name or "", position=str(position), total=str(total))
    )
    return system, "\n\n".join(user)


def redo_messages(
    instructions: Instructions,
    step: WorkflowStep | None,
    what: str,
    *,
    name: str | None,
    current: str,
    node_prompt: str,
    request: str,
    references: list[Piece],
    decisions: list[Piece],
    existing: list[Piece],
    seconds: int | None = None,
    video: VideoTarget | None = None,
) -> tuple[str, str]:
    """(system, user) for writing one node's prompt (or text result) anew,
    from the context alone: an edit with nothing asked. `request` is the
    step's last instruction; `node_prompt`, a text node's own prompt when
    it's the result being written; `existing`, what the step's other nodes
    hold; `seconds`, a video's current length."""
    task = W["redo_task"].format(what=what)
    if name:
        task += " " + W["redo_name"].format(name=name)
    if seconds is not None:
        task += " " + W["redo_seconds"].format(
            low=MIN_SECONDS, high=MAX_SECONDS, current=seconds
        )
    if existing:
        task += " " + W["existing"]
    if video and (directions := video_directions([video])):
        task += "\n" + directions + " " + W["video_ids"]
    language = W["language_redo"].format(what=what)
    system, user = _node_messages(instructions, step, language, task, references, decisions)
    user += [_tag("existing", _body(e), id=e.name or "") for e in existing]
    for tag, text in (("request", request), ("node_prompt", node_prompt), ("current", current)):
        if text.strip():
            user.append(_tag(tag, text))
    # A message can't be empty: with nothing to show, say what to do.
    return system, "\n\n".join(user) or task


def parse_edit(answer: str) -> RunItem:
    """The new text and (a video's) length from an edit's answer. Raises
    RunFormatError if there's no text."""
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        data = {"content": answer}
    text = str(data.get("content") or "").strip() if isinstance(data, dict) else ""
    if not text:
        raise RunFormatError("the model returned no text")
    uses = tuple(name for name in data.get("uses", []) if isinstance(name, str))
    return RunItem(text, seconds=clamp_seconds(data.get("seconds")), uses=uses)
