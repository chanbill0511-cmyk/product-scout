"""Pure, scope-preserving projections of Amazon's versioned evidence."""
from __future__ import annotations
import hashlib
import json
from copy import deepcopy

# A real VEHICLE_LIGHT_ASSEMBLY schema has 21,380 JSON nodes within 411 KB.
# Bound traversal independently of the transport's 1 MiB document limit.
MAX_SCHEMA_NODES = 100_000
MAX_SCHEMA_DEPTH = 64


def content_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def normalize_topics(components, kind):
    output = []
    for endpoint, component in components.items():
        if kind not in endpoint or 'topics' not in endpoint or component.get('status') != 'available':
            continue
        evidence = component.get('last_success') or {}
        payload = evidence.get('payload') or {}
        root = payload if kind == 'return' and isinstance(payload.get('topics'), list) else payload.get('topics', payload)
        if not isinstance(root, dict):
            continue
        groups = [('positiveTopics', 'positive'), ('negativeTopics', 'negative')] if kind == 'review' else [('returnTopics', 'return'), ('returnsTopics', 'return'), ('topics', 'return')]
        if kind == 'return' and isinstance(payload.get('topics'), list):
            root = payload
        for key, sentiment in groups:
            items = root.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                label = item.get('topic') or item.get('topicName')
                if not isinstance(label, str) or not label.strip():
                    continue
                identity = [kind, sentiment, component['entity_type'], component['entity_id'], label.strip()]
                metrics = {name: deepcopy(item.get(raw)) if isinstance(item.get(raw), dict) else None for name, raw in (
                    ('asin', 'asinMetrics'), ('parent_asin', 'parentAsinMetrics'),
                    ('browse_node', 'browseNodeMetrics'), ('child_asin', 'childAsinMetrics'))}
                own = metrics['asin' if component['entity_type'] == 'asin' else 'browse_node'] or {}
                output.append(dict(topic=label.strip(), topic_id='topic_'+content_hash(identity)[:24], kind=kind,
                    sentiment=sentiment, endpoint=endpoint, entity_type=component['entity_type'], entity_id=component['entity_id'],
                    marketplace=component['marketplace'], report_period=deepcopy(evidence.get('report_period')),
                    metrics=metrics, mentions=own.get('numberOfMentions'), star_rating_impact=own.get('starRatingImpact'),
                    source_evidence_id=evidence.get('source_evidence_id'), evidence_version=evidence.get('evidence_version'),
                    payload_hash=evidence.get('payload_hash'), raw=deepcopy(item)))
    # Never merge different polarity/entity/endpoint observations by a shared label.
    return output


def schema_requirements(document):
    """List unconditional root requirements; explicitly expose unresolved logic.

    No remote resolution. Root allOf and local JSON pointers are bounded; nested
    required fields remain inside their owning property rather than root fields.
    """
    required, limitations, seen = {}, [], set()
    scan, count = [(document, 0)], 0
    while scan:
        value, depth = scan.pop()
        count += 1
        if count > MAX_SCHEMA_NODES or depth > MAX_SCHEMA_DEPTH:
            limitations.append('SCHEMA_RESOLUTION_LIMIT')
            break
        if isinstance(value, dict):
            if any(key in value for key in ('if', 'then', 'else', 'anyOf', 'oneOf', 'dependentSchemas', 'dependentRequired')):
                limitations.append('CONDITIONAL_REQUIREMENTS_UNRESOLVED')
            if isinstance(value.get('$ref'), str) and not value['$ref'].startswith('#/'):
                limitations.append('REMOTE_REFERENCE_UNRESOLVED')
            scan.extend((child, depth+1) for child in value.values())
        elif isinstance(value, list):
            scan.extend((child, depth+1) for child in value)
    queue = [(document, 0)]
    while queue:
        node, depth = queue.pop()
        if not isinstance(node, dict):
            continue
        if depth > 32 or len(seen) > 2000:
            limitations.append('SCHEMA_RESOLUTION_LIMIT')
            break
        identity = id(node)
        if identity in seen:
            continue
        seen.add(identity)
        properties = node.get('properties') or document.get('properties') or {}
        for field in node.get('required') or []:
            if isinstance(field, str):
                meta = properties.get(field) or {}
                required[field] = dict(field=field, title=meta.get('title') or field,
                    description=meta.get('description') or '', required=True)
        if any(key in node for key in ('if', 'then', 'else', 'anyOf', 'oneOf', 'dependentSchemas', 'dependentRequired')):
            limitations.append('CONDITIONAL_REQUIREMENTS_UNRESOLVED')
        for child in node.get('allOf') or []:
            queue.append((child, depth+1))
        ref = node.get('$ref')
        if ref:
            if not isinstance(ref, str) or not ref.startswith('#/'):
                limitations.append('REMOTE_REFERENCE_UNRESOLVED')
            else:
                target = document
                try:
                    for part in ref[2:].split('/'):
                        target = target[part.replace('~1', '/').replace('~0', '~')]
                    queue.append((target, depth+1))
                except (KeyError, TypeError):
                    limitations.append('LOCAL_REFERENCE_UNRESOLVED')
    return dict(status='unresolved' if limitations else 'resolved', coverage='unconditional_root_requirements',
                limitations=sorted(set(limitations)), requirements=list(required.values()))
