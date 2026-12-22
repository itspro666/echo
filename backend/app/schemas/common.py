"""Shared schema behaviour."""

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    """Base for schemas read from ORM objects."""

    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    message: str
