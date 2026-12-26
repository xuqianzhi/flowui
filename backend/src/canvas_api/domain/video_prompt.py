"""Directions for the text model writing a video prompt.

These apply to workflow drafts and full rewrites. The planner and providers
still own the prompt sent for rendering, including white models and file labels.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..catalog import Model


@dataclass(frozen=True)
class VideoTarget:
    """The settings of one clip, in the order the writer returns them."""

    model: Model | None  # a saved node may name a model no longer offered
    generate_audio: bool
    white_model: bool = False
    position: int | None = None  # an existing node's place in the step


# Only shared writing principles belong here. Camera, props, cuts and pacing
# come from the user's brief. These instructions never go to the renderer.
_SCENE = (
    "Follow the user's explicit directions over these defaults. Write only the current "
    "scene in `content`. Use other scenes for continuity without replaying or anticipating "
    "their events. Preserve requested timing and verbatim dialogue.\n"
    "Identify who does what. Show the action from onset through completion. Show cause "
    "before effect. Keep positions, contact and resulting motion physically consistent. "
    "Give each shot one focus. Cut repetition.\n"
    "Take timing, actions and dialogue from the current storyboard scene. "
    "Without a storyboard, follow the matching script scene or the project brief. "
    "Use other text references only for appearance and continuity. Never link text nodes. "
    "Name only needed image and video IDs exactly, with their roles."
)
_SOUND = (
    "Keep requested audio, including silence. By default retain dialogue and sound "
    "effects and state 'No background music' in the prompt's language unless the user "
    "explicitly requests music for this clip."
)
_SILENT = "This clip is silent. Do not invent audio or captions."
_WHITE_MODEL = "The attached white model controls motion and timing. Omit its ID."


def video_directions(targets: Sequence[VideoTarget]) -> str:
    """Share each rule once, scoping it to output positions in a mixed batch."""
    groups: dict[str, list[int]] = {}
    for index, target in enumerate(targets, 1):
        groups.setdefault(_SOUND if target.generate_audio else _SILENT, []).append(index)
        if target.white_model and target.model and target.model.white_model:
            groups.setdefault(_WHITE_MODEL, []).append(index)

    if not groups:
        return ""
    lines = [_SCENE]
    if len(targets) == 1 and targets[0].position is not None:
        lines.append(f"This is clip {targets[0].position} in the step.")
    elif targets[0].position is not None:
        positions = ", ".join(str(t.position) for t in targets)
        lines.append(f"The output items fill clip positions {positions} in that order.")
    for rule, indices in groups.items():
        if len(indices) != len(targets):
            noun = "item" if len(indices) == 1 else "items"
            rule = f"Apply only to output {noun} {', '.join(map(str, indices))}. {rule}"
        lines.append(rule)
    return "\n\n".join(lines)
