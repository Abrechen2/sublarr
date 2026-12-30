"""Export the registered API models for openapi-typescript without starting Flask."""

import json

from pydantic.json_schema import models_json_schema

from schemas.api_components import REGISTERED_COMPONENTS


def openapi_document() -> dict:
    # Generate together so nested models also live under components/schemas.
    _, schema = models_json_schema(
        [(model, "validation") for model in REGISTERED_COMPONENTS],
        ref_template="#/components/schemas/{model}",
    )
    return {
        "openapi": "3.1.0",
        "info": {"title": "Sublarr API components", "version": "1"},
        "paths": {},
        "components": {"schemas": schema["$defs"]},
    }


if __name__ == "__main__":
    print(json.dumps(openapi_document()))
