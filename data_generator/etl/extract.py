"""Read FHIR resources from the Synthea bundles."""

import json
from collections.abc import Iterator
from pathlib import Path


def read_resources(folder: Path, pattern: str, resource_type: str) -> Iterator[dict]:
    """Yield every resource of `resource_type` in the bundles matching `pattern`.

    Files are sorted because Path.glob() order is not guaranteed, and any
    random draw over this sequence must be the same on every machine.
    """
    for path in sorted(Path(folder).glob(pattern)):
        bundle = json.loads(path.read_text())
        for entry in bundle.get("entry", []):
            resource = entry["resource"]
            if resource["resourceType"] == resource_type:
                yield resource
