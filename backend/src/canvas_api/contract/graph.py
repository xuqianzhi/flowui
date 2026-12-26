"""Nodes and edges: the canvas document.

A node takes a prompt and generates one kind of media (text, image or video).
An edge source -> target means "target references source": when the target
is generated, the source's selected output is used as an input.

Prompt mentions
---------------
A prompt refers to another node by containing its ID (its ``name``), e.g.
``"the fox from fox_1 running through snow"``; links exist exactly when a
prompt mentions their source (see contract/README.md), except that a node of
the same workflow step is linked only once it has an output. Video prompts
require ``@{name}`` for text inputs. Each name stays in the scene and its
selected text appears once in a separate reference section. Standalone
text and image prompts inline each occurrence. Providers label media
in attachment order.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .common import (
    CompleteModel,
    ContractModel,
    EdgeId,
    MaterialId,
    MediaKind,
    NodeId,
    NodeSource,
    OutputId,
    Position,
    ProjectId,
    Size,
    Timestamp,
)

NAME_MAX = 80


def normalize_name(name: str | None) -> str | None:
    """Trim and collapse whitespace; blank means "no name"."""
    if name is None:
        return None
    cleaned = " ".join(name.split())
    return cleaned or None


def name_key(name: str) -> str:
    """What uniqueness compares: case- and spacing-insensitive."""
    return " ".join(name.split()).casefold()


# --- Per-kind generation settings --------------------------------------------


# A model's ID from the catalog (getModels); "" means the default.
ModelId = Annotated[str, Field(max_length=60)]


class TextParams(CompleteModel):
    kind: Literal["text"] = "text"
    model: ModelId = ""


class ImageParams(CompleteModel):
    kind: Literal["image"] = "image"
    model: ModelId = ""
    size: Literal["auto", "1024x1024", "1536x1024", "1024x1536"] = "auto"
    quality: Literal["auto", "low", "medium", "high"] = "auto"


VideoRatio = Literal["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"]


class VideoParams(CompleteModel):
    kind: Literal["video"] = "video"
    model: ModelId = ""
    resolution: Literal["480p", "720p", "1080p"] = "480p"
    # A new node's, unless given: its collection's ``default_video_ratio``.
    ratio: VideoRatio = "9:16"
    duration_s: int = Field(default=4, ge=4, le=15)
    generate_audio: bool = True
    # Null lets Seedance pick one.
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)


NodeParams = Annotated[TextParams | ImageParams | VideoParams, Field(discriminator="kind")]


def default_params(kind: MediaKind) -> TextParams | ImageParams | VideoParams:
    return {
        MediaKind.text: TextParams,
        MediaKind.image: ImageParams,
        MediaKind.video: VideoParams,
    }[kind]()


# --- A collection's defaults for new nodes -----------------------------------
# The same settings as above; a video's ratio is the collection's own
# ``default_video_ratio``.


class ImageDefaults(CompleteModel):
    model: ModelId = ""
    size: Literal["auto", "1024x1024", "1536x1024", "1024x1536"] = "auto"
    quality: Literal["auto", "low", "medium", "high"] = "auto"


class VideoDefaults(CompleteModel):
    model: ModelId = ""
    resolution: Literal["480p", "720p", "1080p"] = "480p"
    duration_s: int = Field(default=4, ge=4, le=15)
    generate_audio: bool = True


class TextDefaults(CompleteModel):
    model: ModelId = ""


class NodeDefaults(CompleteModel):
    text: TextDefaults = Field(default_factory=TextDefaults)
    image: ImageDefaults = Field(default_factory=ImageDefaults)
    video: VideoDefaults = Field(default_factory=VideoDefaults)


def _check_params_kind(kind: MediaKind | None, params: object) -> None:
    if kind is not None and params is not None and params.kind != kind:  # type: ignore[attr-defined]
        raise ValueError(f"params.kind {params.kind!r} does not match node kind {kind.value!r}")  # type: ignore[attr-defined]


# --- Nodes ---------------------------------------------------------------------


class Node(CompleteModel):
    id: NodeId
    project_id: ProjectId
    kind: MediaKind
    # The node's ID, shown as "ID" in the UI (``id`` is the internal key):
    # optional, unique in the project ignoring case, letters (any script),
    # digits, "_" and "-". A node needs one for anything to refer to it, and
    # prompts refer to it by containing it.
    name: str | None = None
    source: NodeSource = NodeSource.generate
    # The material whose file it was given, while that is in the library.
    material_id: MaterialId | None = None
    position: Position
    size: Size | None = None
    prompt: str = ""
    params: NodeParams
    # A generated video node's white model reference: the video node whose
    # camera, motion and timing it copies, but not its looks. It is linked like
    # a node the prompt mentions.
    white_model_id: NodeId | None = None
    # The take that downstream references resolve to. Null until the node has
    # produced an output; set automatically to the newest take on success.
    selected_output_id: OutputId | None = None
    # Workflow nodes (see contract/workflow.py): the step that made them,
    # and their number in its last run (1-based).
    workflow_step: str | None = None
    workflow_item: int | None = None
    # A workflow node whose prompt (or, for text, result) was changed after
    # its step's run made it: running the step again would lose that.
    edited: bool = False
    created_at: Timestamp
    updated_at: Timestamp

    @model_validator(mode="after")
    def _params_match_kind(self) -> Node:
        _check_params_kind(self.kind, self.params)
        return self


class NodeCreate(ContractModel):
    kind: MediaKind
    position: Position
    # Fails with ``duplicate_name`` if another node has it. Blank means none.
    name: str | None = Field(default=None, max_length=NAME_MAX)
    size: Size | None = None
    prompt: str = Field(default="", max_length=20_000)
    # Omit to use the defaults for `kind`.
    params: NodeParams | None = None

    @model_validator(mode="after")
    def _params_match_kind(self) -> NodeCreate:
        _check_params_kind(self.kind, self.params)
        return self


class NodeMove(ContractModel):
    node_id: NodeId
    position: Position


class NodeMoves(ContractModel):
    """Several nodes moved at once (say, tidied onto a grid): saved together,
    or not at all."""

    moves: list[NodeMove] = Field(min_length=1, max_length=2000)


class NodeUpdate(ContractModel):
    """Partial update: omitted fields are left as they are.

    ``kind`` can change; when it does and ``params`` is omitted, params reset
    to the new kind's defaults. Existing outputs stay attached to the node,
    but ``selected_output_id`` is cleared if it no longer matches the kind.
    Uploaded nodes cannot change kind or params.
    """

    kind: MediaKind | None = None
    # Explicit null (or blank) removes the name. Fails with ``duplicate_name``.
    name: str | None = Field(default=None, max_length=NAME_MAX)
    position: Position | None = None
    size: Size | None = None
    prompt: str | None = Field(default=None, max_length=20_000)
    params: NodeParams | None = None
    # Explicit null removes it. Setting one needs the collection's
    # ``white_model_reference``, and fails with ``cycle`` if that node depends
    # on this one.
    white_model_id: NodeId | None = None
    selected_output_id: OutputId | None = None

    @model_validator(mode="after")
    def _params_match_kind(self) -> NodeUpdate:
        _check_params_kind(self.kind, self.params)
        return self


# --- Edges (references) --------------------------------------------------------


class Edge(CompleteModel):
    """``target_node_id`` references ``source_node_id``: the source's selected
    output is one of the target's inputs."""

    id: EdgeId
    project_id: ProjectId
    source_node_id: NodeId
    target_node_id: NodeId
    # A workflow edge: feeds the target the source step's approved take.
    # Made and removed by the workflow only.
    workflow: bool = False
    created_at: Timestamp


class EdgeCreate(ContractModel):
    """Fails with ``self_reference``, ``duplicate_edge``, ``cycle``, or
    ``no_id`` when the source has no ID.

    Links follow prompts: creating one appends the source's ID to the
    target's prompt (and deleting one removes the mentions).
    """

    source_node_id: NodeId
    target_node_id: NodeId
