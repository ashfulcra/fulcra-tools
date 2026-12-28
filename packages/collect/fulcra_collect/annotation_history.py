"""Convert one observed annotation to its live Event shape without writing.

Callers retain the original envelope separately, validate the served schema,
check exclusions and reconcile by ID. A converted row proves no coverage.
"""
from datetime import datetime
import re
from uuid import UUID

from fulcra_common.v1 import build_event_record


def annotation_event(raw, *, account_id, source_type, destination, stream):
    """Keep original primary sources, tags, note and UTC precision.

    Never hash the rendered title or reconstruct a device identity from a URL.
    Historical browser v1/v2 hashes remain distinct from new v3 captures.
    """
    family, definition = source_type.split("/")
    binding = "com.fulcradynamics.annotation." + definition
    metadata = raw["metadata"]
    if (not account_id or metadata["fulcra_userid"] != account_id
            or str(UUID(definition)) != definition or metadata["id"] != definition
            or metadata["deleted_at"] is not None or raw["source_id"] != binding
            or metadata["fulcra_source_id"] != binding
            or family != ("MomentAnnotation" if stream == "journal" else "DurationAnnotation")):
        raise ValueError("wrong annotation binding")
    sources, tags = raw["sources"], raw["tags"]
    if (not isinstance(sources, list) or not isinstance(tags, list) or binding not in sources
            or any(not isinstance(s, str) or not s.strip() for s in sources)
            or any(s.startswith("com.fulcradynamics.annotation.") and s != binding for s in sources)
            or len(set(sources)) != len(sources) or len(set(tags)) != len(tags)
            or any(str(UUID(tag)) != tag for tag in tags)):
        raise ValueError("invalid annotation provenance")
    primary, = [s for s in sources if s.startswith((
        "com.fulcra.media.", "com.fulcra.attention.", "com.fulcra.dayone."))]
    when = raw["recorded_at"]
    note = raw["note"]
    if note is not None and not isinstance(note, str):
        raise ValueError("invalid annotation note")
    if stream == "journal":
        if not re.fullmatch(r"com\.fulcra\.dayone\.[a-f0-9]{16}", primary) or note is None:
            raise ValueError("invalid Day One identity or note")
        start = end = datetime.fromisoformat(when)
        fields = dict(note=note, title=None, external_ids=None, dayone_tag_names=None,
                      legacy_record=dict(version=1, converter="collect.journal.reader.v1",
                                         source_api_version="v1alpha1", source_data_type=source_type, raw=raw))
    else:
        start = datetime.fromisoformat(when["start_time"])
        end = datetime.fromisoformat(when["end_time"])
        fields = dict(note=note, title=None, external_ids=None, duration_seconds=(end - start).total_seconds())
        if stream == "attention":
            if not re.fullmatch(r"com\.fulcra\.attention\.v[123]\.[a-f0-9]{16}", primary) or not note:
                raise ValueError("invalid Attention identity or note")
            match = re.fullmatch(r"(?:(.*) — )?(https?://\S+)", note)
            category = None
            if match:
                fields["title"], url = match.groups()
            elif note.startswith("Attention: ") and note[11:].strip():
                category, url = note[11:], None
            else:
                raise ValueError("unknown Attention note format")
            fields.update(service="web", category=category, url=url, og_description=None,
                          favicon_url=None, parent_source_id=None,
                          external_ids=dict(client="legacy-annotation", device=None, device_label=None,
                                            chrome_identity=None, host=None, lang=None, og_type=None))
        elif stream in ("watched", "listened", "read", "activity") and primary.startswith("com.fulcra.media."):
            importer = primary.split(".", 4)[3]
            if not importer or len(primary.split(".", 4)) != 5:
                raise ValueError("incomplete media identity")
            fields.update(category=stream, importer=importer, service=None, timestamp_confidence=None)
        else:
            raise ValueError("unsupported annotation stream")
    return build_event_record(data_type=destination, source_id=primary, start_time=start, end_time=end,
                              tags=tags, extra_sources=sources, fields=fields)
