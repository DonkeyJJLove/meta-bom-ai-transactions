"""In-process JSON evidence transport for the offline M7 experiment on Moon."""
import re

from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials

from . import observer


class LocalEvidenceReader:
    """Cache route metadata only. Every read authenticates and signs a new snapshot."""

    def __init__(self, app):
        routes = [route for route in app.routes if isinstance(route, APIRoute)
                  and route.path == "/v1/cases/{op}/evidence" and route.methods == {"GET"}]
        if len(routes) != 1:
            raise ValueError("expected exactly one production evidence route")
        route = routes[0]
        dependencies = [dependency.call for dependency in route.dependant.dependencies]
        params = {field.name: field for field in route.dependant.query_params}
        if (dependencies != [observer.bearer] or set(params) != {"challenge", "format"}
                or route.response_model is not observer.Evidence):
            raise ValueError("incompatible evidence route contract")
        self._route = route
        self._challenge = params["challenge"]

    def read(self, op: str, challenge: str, bearer_token: str) -> dict:
        # The experiment issues native UUID-hex case IDs and mandatory fresh challenges.
        if not isinstance(op, str) or not re.fullmatch(r"[0-9a-f]{32}", op):
            raise HTTPException(404, "case unavailable")
        if not isinstance(challenge, str):
            raise HTTPException(422, "a challenge is required")
        value, errors = self._challenge.validate(challenge, loc=("query", "challenge"))
        if errors:
            raise HTTPException(422, "invalid challenge")
        if not isinstance(bearer_token, str) or not bearer_token:
            raise HTTPException(401, "invalid or expired credential")
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=bearer_token)
        route = self._route
        raw = route.endpoint(op=op, format="json", challenge=value, creds=creds)
        return route.response_model.model_validate(raw).model_dump(
            mode="json", by_alias=route.response_model_by_alias,
            include=route.response_model_include, exclude=route.response_model_exclude,
            exclude_unset=route.response_model_exclude_unset,
            exclude_defaults=route.response_model_exclude_defaults,
            exclude_none=route.response_model_exclude_none)
