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


# Condensed from the English and Chinese ModelArk sd2-pe 0.1.0, sd25-pe 0.1.1
# and Alibaba Model Studio wan3-pe 0.2.0 guides. FlowUI names files by node ID.
_SCENE = (
    "Write only filmable scene directions in `content`. Establish the subject, setting, "
    "action and final visible state. Preserve cast and prop counts, ownership, "
    "screen direction, event order and outcome. Show the cause before the reaction. "
    "Match the surrounding scenes and keep continuous takes continuous. "
    "Fit the action to the available time. Preserve explicit event timings without "
    "inventing timestamps. Keep total duration, aspect ratio, resolution, frame rate "
    "and the audio toggle out of the scene. Omit commentary and generic quality claims.\n"
    "Put each needed reference's exact project ID next to the subject, style, setting "
    "or motion it supplies. Follow the user's mappings. Never list unused IDs, even "
    "as exclusions. Leave file numbering to the renderer. Describe references only "
    "from supplied facts and visible details. Never claim to have seen unattached media.\n"
    "Preserve dialogue and on-screen text verbatim in their original languages. "
    "Bind each line to its speaker and moment. Distinguish speech, sound effects, "
    "music and visible text. Only add subtitles when requested."
)

_SEEDANCE_20 = (
    "For one action, write one concise shot. For a multi-shot scene, establish the "
    "setting, style and light once, then number shots in story order. Use one camera "
    "movement or a fixed view per shot. Say what the camera follows and where it "
    "ends. Pair each reference ID with a concrete noun. Keep different people's "
    "positions and actions distinct."
)
_SEEDANCE_25 = (
    "Separate the roles of multiple references. Adopt only the intended attributes "
    "of each. Two views of one person still depict one person. Describe the opening "
    "state, the visible change and the end state. Carry the result of each physical "
    "action into the next. Express emotion through observable reactions. Avoid "
    "adding cuts, effects or sound just to fill a template."
)
_WAN_30 = (
    "Organize the existing story without adding plot. Start with the core task and "
    "reference roles, then give the plot in order with each speaker's words at the "
    "right moment. Use short sections in the requested language for complex scenes. "
    "Include camera directions only when relevant. Apart from the audio directions, "
    "include only exclusions the user explicitly requested. Keep simple clips brief."
)
_DIRECTIONS = {
    "seedance-2.0": _SEEDANCE_20,
    "seedance-2.5": _SEEDANCE_25,
    "wan-3.0": _WAN_30,
}

_SOUND = (
    "Write audio directions in each clip's `content`. Keep dialogue, synchronized sound "
    "effects and natural ambience unless the user restricts them. Preserve explicit "
    "audio restrictions, including silence, on rewrites. Unless the user explicitly "
    "requests background music for this clip, state in the prompt's language: "
    "'Only the described scene sounds are audible. No background music, instrumental "
    "backing or added score at any point.' Never infer a music request from mood, "
    "style, reference audio or another clip. If music is requested, specify where it "
    "plays and omit any conflicting ban."
)
_SILENT = (
    "This clip is silent. Add no sound, narration or substitute captions. Keep any "
    "explicitly requested speech verbatim with its speaker and mark it as inaudible "
    "in the scene so the conflict is visible in the draft."
)
_WHITE_MODEL = (
    "An attached white model already controls camera, framing, cuts, blocking, "
    "motion and timing. Leave those directions and the blockout ID to the renderer. "
    "Describe story intent, appearance, materials and lighting from the brief and "
    "images. Map shapes to subjects only when their correspondence is known."
)


def video_directions(targets: Sequence[VideoTarget]) -> str:
    """Share each rule once, scoping it to output positions in a mixed batch."""
    groups: dict[str, list[int]] = {}
    for index, target in enumerate(targets, 1):
        if target.model is None:
            continue
        rule = _DIRECTIONS.get(target.model.public_id or target.model.id)
        if not rule:
            continue
        groups.setdefault(_SCENE, []).append(index)
        groups.setdefault(rule, []).append(index)
        groups.setdefault(_SOUND if target.generate_audio else _SILENT, []).append(index)
        if target.white_model and target.model.white_model:
            groups.setdefault(_WHITE_MODEL, []).append(index)

    if not groups:
        return ""
    lines = []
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
