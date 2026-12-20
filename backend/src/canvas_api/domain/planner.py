"""Turn a node and its references into a job: which provider call, with what.

This is the routing table from contract/README.md, and picks the model (a
non-admin gets the public one in place of an admin-only one). It only plans;
the worker runs the plan.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..catalog import RETIRED, Catalog
from ..contract import (
    MAX_IMAGE_REFS,
    MAX_VIDEO_REFS,
    ErrorCode,
    JobInput,
    MediaKind,
    Node,
    Operation,
    Output,
    Provider,
    ResolvedRef,
)
from ..errors import ApiError
from .graph import MENTION
from .mentions import mentioned, replace_mentions
from .white_model import WHITE_MODEL_PROMPTS
from .workflow import W


@dataclass(frozen=True)
class Reference:
    node: Node
    output: Output


@dataclass(frozen=True)
class Plan:
    provider: Provider
    operation: Operation
    job_input: JobInput


def _article(kind: MediaKind) -> str:
    return "an" if kind == MediaKind.image else "a"


def _route(kind: MediaKind, image_refs: int, video_refs: int) -> Operation:
    if video_refs > MAX_VIDEO_REFS[kind]:
        if MAX_VIDEO_REFS[kind] == 0:
            raise ApiError(
                409,
                ErrorCode.unsupported_ref,
                f"{_article(kind)} {kind.value} node cannot use a video as an input; "
                "connect it to a video node instead",
            )
        raise ApiError(
            409,
            ErrorCode.too_many_refs,
            f"a {kind.value} node takes at most {MAX_VIDEO_REFS[kind]} video references",
        )
    if image_refs > MAX_IMAGE_REFS[kind]:
        raise ApiError(
            409,
            ErrorCode.too_many_refs,
            f"a {kind.value} node takes at most {MAX_IMAGE_REFS[kind]} image references",
        )
    if kind == MediaKind.text:
        return Operation.text_generate
    if kind == MediaKind.image:
        return Operation.image_edit if image_refs else Operation.image_generate
    return Operation.video_generate


def _resolve_prompt(prompt: str, refs: list[Reference]) -> str:
    """Inline text references at their mentions. Image and video mentions are
    left as tokens; each provider rewrites them into its own labels."""
    texts = {r.node.id: r.output.text or "" for r in refs if r.output.kind == MediaKind.text}

    def replace(match):
        node_id = match.group(1)
        return texts.get(node_id, match.group(0))

    return MENTION.sub(replace, prompt).strip()


def _white_model(node: Node, refs: list[Reference]) -> Reference | None:
    """The node's white model among its inputs; 409 if it has one that can't
    be used."""
    if node.white_model_id is None:
        return None
    found = next((r for r in refs if r.node.id == node.white_model_id), None)
    if found is None or found.output.kind != MediaKind.video:
        raise ApiError(
            409,
            ErrorCode.missing_ref_output,
            "the white model reference is no longer a video here; pick another or remove it",
            {"node_id": node.white_model_id},
        )
    return found


def plan(
    node: Node,
    refs: list[Reference],
    catalog: Catalog | None = None,
    admin: bool = False,
    allowed: frozenset[str] | None = None,
) -> Plan:
    """Validate a generate request and decide what to run.

    `refs` holds each referenced node with its selected output; callers raise
    `missing_ref_output` for references without one before calling this.
    `allowed` (the models of the owner's plan) picks a node's default.
    The wording the backend adds follows the prompt's language. A white model is
    the first video sent, after its model's fixed prompt (white_model.py).
    """
    # Inputs go in the order the prompt first mentions their IDs, and each
    # mention becomes an internal token the providers turn into their labels
    # (image 1, 图片1...) or, for text, the text itself.
    ids = {r.node.name: r.node.id for r in refs if r.node.name}
    order = mentioned(node.prompt, ids)
    refs = sorted(
        refs, key=lambda r: order.index(r.node.id) if r.node.id in order else len(order)
    )
    node = node.model_copy(
        update={"prompt": replace_mentions(node.prompt, ids, lambda nid, _: f"@{{{nid}}}")}
    )

    white = _white_model(node, refs)
    if white:
        refs = [white, *(r for r in refs if r is not white)]

    image_refs = sum(r.output.kind == MediaKind.image for r in refs)
    video_refs = sum(r.output.kind == MediaKind.video for r in refs)
    operation = _route(node.kind, image_refs, video_refs)
    catalog = catalog or Catalog()
    model = catalog.get(node.kind, node.params.model, allowed)
    if model.public_id and not admin:
        # An admin set it on the node: anyone else sees, and gets, this one.
        model = catalog.get(node.kind, model.public_id)
    # The job records the model it ran, even for a node naming none.
    params = node.params.model_copy(update={"model": model.id})
    if node.kind == MediaKind.video and node.params.model in RETIRED:
        # Its resolution was picked at the old model's price: use the cheapest.
        params = params.model_copy(update={"resolution": "480p"})
    catalog.check(model, params, image_refs, video_refs, white is not None)

    prompt = _resolve_prompt(node.prompt, refs)
    if not prompt:
        raise ApiError(422, ErrorCode.validation_error, "the prompt is empty")
    if white:
        prompt = WHITE_MODEL_PROMPTS[model.id].before(prompt, f"@{{{white.node.id}}}")

    return Plan(
        provider=catalog.provider(model),
        operation=operation,
        job_input=JobInput(
            prompt=prompt,
            params=params,
            refs=[
                ResolvedRef(node_id=r.node.id, output_id=r.output.id, kind=r.output.kind)
                for r in refs
            ],
            system=W["plain"] if node.kind == MediaKind.text else "",
        ),
    )
