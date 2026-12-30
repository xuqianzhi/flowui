"""Workflow context shared by step planning, text generation and AI edits."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import PurePath

from ..contract import (
    MAX_IMAGE_REFS,
    ErrorCode,
    JobInput,
    MediaKind,
    Node,
    Output,
    Project,
    ResolvedRef,
    TextParams,
    WorkflowStep,
)
from ..domain.mentions import mentioned
from ..domain.workflow import Instructions, Piece, carried_piece, image_label, text_messages
from ..errors import ApiError
from ..providers.base import RefFile, RefPayload
from ..store import Store


def ref_file(
    store: Store, node_id: str, asset_id: str, *, source_model: str | None = None
) -> RefFile:
    """A stored asset as a provider reference (its bytes read on demand)."""
    asset, key = store.asset_file(asset_id)
    return RefFile(
        node_id=node_id,
        kind=asset.kind,
        mime=asset.mime,
        name=PurePath(key).name,
        read=partial(store.files.read, key),
        url=partial(store.files.web_link, key),
        source_model=source_model,
    )


Source = tuple[Node, Output]


def pieces(
    sources: list[Source], carried: list[tuple[str, Node, Output]]
) -> tuple[list[Piece], list[Piece]]:
    """Attach mentioned images in order. A mention supersedes an automatic carry."""
    references = []
    images = 0
    for node, output in sources:
        label = None
        text = output.text
        if output.kind == MediaKind.image and output.asset is not None:
            images += 1
            label = image_label(images)
        if output.kind == MediaKind.video:
            # Text models get the description, never the video itself.
            text = carried_piece("", node, output).text
        references.append(Piece(kind=output.kind.value, text=text, label=label, name=node.name))
    taken = {n.id for n, _ in sources}
    decisions = [carried_piece(s, n, o) for s, n, o in carried if n.id not in taken]
    return references, decisions


def check_image_count(sources: list[Source]) -> None:
    count = sum(o.kind == MediaKind.image and o.asset is not None for _, o in sources)
    if count > MAX_IMAGE_REFS[MediaKind.text]:
        raise ApiError(
            409, ErrorCode.too_many_refs, "too many image references for a text node"
        )


def load_images(
    store: Store, sources: list[Source], cache: dict[str, RefPayload] | None = None
) -> list[RefPayload]:
    """A step can reuse a reference across planning and many independent writers."""
    if cache is None:
        cache = {}
    images = []
    for node, output in sources:
        if output.kind != MediaKind.image or output.asset is None:
            continue
        if output.id not in cache:
            cache[output.id] = ref_file(store, node.id, output.asset.id).load()
        images.append(cache[output.id])
    return images


@dataclass(frozen=True)
class StepContext:
    """The step's shared brief. A batch reads it once before planning assignments."""

    instructions: Instructions
    step: WorkflowStep
    request: str
    sources: list[Source]
    carried: list[tuple[str, Node, Output]]

    @classmethod
    def read(
        cls, store: Store, project: Project, step: WorkflowStep, request: str
    ) -> StepContext:
        sources = [
            (n, o)
            for n, o in store.mentioned_nodes(project.id, request, step.kind)
            if n.workflow_step != step.key
        ]
        return cls(
            Instructions.of(project),
            step,
            request,
            sources,
            store.carried_forward(project, step.key),
        )

    @classmethod
    def for_node(
        cls, store: Store, project: Project, step: WorkflowStep, node_id: str
    ) -> tuple[StepContext, list[Node], int]:
        runs = store.list_runs(project.id)
        request = next((r.prompt for r in runs if r.step == step.key), "")
        nodes = store.step_nodes(project.id, step.key)
        for position, node in enumerate(nodes, 1):
            if node.id == node_id:
                return cls.read(store, project, step, request), nodes, position
        raise ApiError(404, ErrorCode.not_found, "the workflow node no longer exists")

    def text_input(
        self,
        *,
        name: str | None,
        position: int,
        total: int,
        prompt: str,
        model: str,
        inputs: list[Source],
    ) -> tuple[JobInput, list[Source]]:
        """Freeze the messages and reference order for a batch item or a single take."""
        if not prompt.strip():
            raise ApiError(422, ErrorCode.validation_error, "the prompt is empty")
        # The step's mentions come first. Keep its labels stable when a node adds more.
        ids = {n.name: n.id for n, _ in inputs if n.name}
        rank = {key: i for i, key in enumerate(mentioned(prompt, ids))}
        extra = sorted(inputs, key=lambda r: rank.get(r[0].id, len(rank)))
        taken = {n.id for n, _ in self.sources}
        sources = self.sources + [(n, o) for n, o in extra if n.id not in taken]
        images = [(n, o) for n, o in sources if o.kind == MediaKind.image and o.asset]
        check_image_count(images)
        references, decisions = pieces(sources, self.carried)
        system, user = text_messages(
            self.instructions,
            self.step,
            self.request,
            references,
            decisions,
            name=name,
            position=position,
            total=total,
            prompt=prompt,
        )
        job = JobInput(
            system=system,
            text_image_names=[n.name for n, _ in images],
            prompt=user,
            params=TextParams(model=model),
            refs=[
                ResolvedRef(node_id=n.id, output_id=o.id, kind=o.kind)
                for n, o in sources
                if o.kind != MediaKind.video
            ],
        )
        return job, images
