"""Validated JSON structure for chapter lecture scripts."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from . import SCHEMA_VERSION
from .utils import estimate_duration

SECTION_KINDS = [
    "introduction", "objectives", "prerequisites", "basic_explanation", "detailed_explanation",
    "terminology", "definition", "formula", "symbols", "derivation", "worked_example",
    "practical_example", "common_mistakes", "summary", "revision_questions", "custom",
]
TEMPLATES = ["title", "concept_map", "bullets", "definition", "formula", "worked_example", "flowchart", "bar_chart",
             "classroom", "neural_network", "array", "summary", "quiz"]


class SourceRef(BaseModel):
    document: str = "source"
    page: Optional[int] = None
    slide: Optional[int] = None
    line: Optional[int] = None
    paragraph: Optional[int] = None
    notes: Optional[bool] = None


class FormulaData(BaseModel):
    expression: str
    lhs: Optional[str] = None
    rhs: Optional[str] = None
    symbols: list[dict[str, Any]] = Field(default_factory=list)  # {"symbol","meaning","from_source"}
    example: Optional[dict[str, Any]] = None


class AnimationInstructions(BaseModel):
    template: str = "bullets"
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("template")
    @classmethod
    def _tpl(cls, v: str) -> str:
        return v if v in TEMPLATES else "bullets"


class Section(BaseModel):
    section_id: str
    kind: str = "custom"
    title: str = ""
    narration: str
    scene_description: str = ""
    on_screen_text: list[str] = Field(default_factory=list)
    formula_data: Optional[FormulaData] = None
    animation_instructions: AnimationInstructions = Field(default_factory=AnimationInstructions)
    source_references: list[SourceRef] = Field(default_factory=list)
    estimated_duration: float = 0.0
    origin: Literal["source", "supplementary", "mixed"] = "source"
    needs_review: bool = False

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        return v if v in SECTION_KINDS else "custom"

    @field_validator("narration")
    @classmethod
    def _narr(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("narration must not be empty")
        if len(v) > 12000:
            raise ValueError("narration is too long for one section (max 12000 characters)")
        return v

    @field_validator("on_screen_text")
    @classmethod
    def _ost(cls, v: list[str]) -> list[str]:
        return [str(x)[:200] for x in v if str(x).strip()][:10]


class ChapterScript(BaseModel):
    schema_version: str = SCHEMA_VERSION
    project_id: str
    chapter_id: str
    chapter_title: str
    language: str = "en"
    generator: str = "local-rules"
    status: Literal["draft", "approved"] = "draft"
    sections: list[Section] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)

    @field_validator("sections")
    @classmethod
    def _unique(cls, v: list[Section]) -> list[Section]:
        ids = [s.section_id for s in v]
        if len(ids) != len(set(ids)):
            raise ValueError("section_id values must be unique")
        return v


def validate_script(data: dict, recompute_durations: bool = True, wpm: int = 140) -> dict:
    """Validate & normalise a script dict. Raises ValueError with readable message."""
    try:
        model = ChapterScript.model_validate(data)
    except ValidationError as e:
        msgs = []
        for err in e.errors()[:8]:
            loc = ".".join(str(x) for x in err["loc"])
            msgs.append(f"{loc}: {err['msg']}")
        raise ValueError("Invalid script JSON — " + "; ".join(msgs)) from e
    out = model.model_dump(exclude_none=True)
    if recompute_durations:
        for s in out["sections"]:
            s["estimated_duration"] = estimate_duration(s["narration"], wpm)
    return out


def script_duration(script: dict) -> float:
    return round(sum(s.get("estimated_duration", 0) for s in script.get("sections", [])), 1)
