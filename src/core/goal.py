from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Goal(BaseModel):
    """The user-owned objective carried through menu routing and voice handoff."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    objective: str = Field(min_length=5, max_length=1000)
    context: str = Field(default="", max_length=2000)
    success_criteria: str = Field(default="", max_length=1000)
    reach_human: bool = True

    @model_validator(mode="before")
    @classmethod
    def accept_plain_objective(cls, value):
        if isinstance(value, str):
            return {"objective": value}
        return value

    @field_validator("objective")
    @classmethod
    def objective_is_meaningful(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The goal objective cannot be blank")
        return value

    @classmethod
    def from_value(cls, value: "Goal | str | dict") -> Self:
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            return cls(objective=value)
        return cls.model_validate(value)

    def for_prompt(self) -> str:
        parts = [f"Objective: {self.objective}"]
        if self.reach_human:
            parts.append("Primary navigation target: reach a human representative as soon as the menu offers that option.")
        if self.context:
            parts.append(f"Context: {self.context}")
        if self.success_criteria:
            parts.append(f"Success criteria: {self.success_criteria}")
        return "\n".join(parts)
