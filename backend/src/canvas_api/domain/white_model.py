"""White model references (白膜参考): an untextured 3D animation, say from
Blender, that a video copies its camera, motion and timing from, but not its
looks.

Which models take one is in catalog.py (``Model.white_model``). Each of them
has its own fixed prompt here, put before the node's prompt: they are told in
different ways, so wording is never shared by accident.
"""

from __future__ import annotations

from dataclasses import dataclass

from .workflow import video_uses_cjk


@dataclass(frozen=True)
class WhiteModelPrompt:
    """``{video}`` is where the prompt names the white model (its provider's
    label for it, such as "video 1"). `zh` is used before a prompt written in
    Chinese ("": `en` always)."""

    en: str
    zh: str = ""

    def before(self, prompt: str, video: str) -> str:
        text = self.zh if self.zh and video_uses_cjk(prompt) else self.en
        return f"{text.replace('{video}', video)}\n\n{prompt}"


# By model ID. Every model that takes a white model needs an entry.
WHITE_MODEL_PROMPTS: dict[str, WhiteModelPrompt] = {
    # Takes it as an ordinary reference video, so the wording does the work.
    # It follows the 白模参考/渲染 section of Volcengine's Seedance 2.5 prompt
    # guide: say what to take from the video, and what not to.
    "seedance-2.5": WhiteModelPrompt(
        en=(
            "{video} is a white model (an untextured 3D blockout). Use it as the only "
            "reference for camera movement, shot order, cuts, framing, pacing, and the "
            "position and motion of every subject, and follow it strictly: add no shots "
            "and change no movement. Do not take its colors, materials, lighting, "
            "background or rendering style. How everything looks comes from the reference "
            "images and the description below."
        ),
        zh=(
            "{video}是白模参考视频，是整支视频运镜、镜头顺序、切镜、景别、节奏以及"
            "各主体位置和运动轨迹的唯一参考，请严格遵循：不新增镜头，不改变运动。"
            "不要参考它的颜色、材质、光影、背景和渲染风格。"
            "画面风格、角色和场景的外观以参考图和以下描述为准。"
        ),
    ),
}
