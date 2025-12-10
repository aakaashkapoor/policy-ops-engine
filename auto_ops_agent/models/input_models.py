"""Input models matching the structure of input.json."""

from pydantic import BaseModel


class RawRequest(BaseModel):
    """A raw operations/access request as received from input.json.
    
    Attributes:
        id: Unique identifier for this request (e.g., "req_001").
        user_email: Email of the requesting user.
        department: Department/role of the user (maps to policy roles).
        raw_text: Free-form text describing the request.
    """

    id: str
    user_email: str
    department: str
    raw_text: str
