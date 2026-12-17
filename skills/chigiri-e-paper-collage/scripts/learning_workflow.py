"""Local run reports and explicitly published, progressively disclosed skill knowledge."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, unquote, urlsplit
import uuid


SKILL_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_ROOT = SKILL_ROOT / 'references' / 'knowledge'
OUTCOMES = {'completed', 'completed_with_issues', 'failed', 'paused', 'interrupted'}
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$')
CANDIDATE_RE = re.compile(
    r'<!-- candidate:([A-Za-z0-9][A-Za-z0-9._-]{0,79}) status=(candidate|selected|conflict) -->\s*\n'
    r'(.*?)\n<!-- /candidate -->', re.DOTALL)
LINK_RE = re.compile(r'(!?\[[^\]]*\])\(([^)]+)\)')
INDEX_START = '<!-- published-entries:start -->'
INDEX_END = '<!-- published-entries:end -->'


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _load_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def _run_root(run_path) -> Path:
    path = Path(run_path).expanduser().resolve()
    root = path.parent if path.is_file() else path
    if not (root / 'run.json').is_file():
        raise FileNotFoundError(f'run.json not found under {root}')
    return root


def _paths(root: Path):
    learning = root / 'learning'
    return {
        'root': root,
        'learning': learning,
        'context': learning / 'context.json',
        'report': learning / 'report.md',
        'history': learning / 'history',
        'pending': learning / 'pending',
        'events': learning / 'events.jsonl',
        'usage': learning / 'knowledge-usage.jsonl',
    }


def _rebase_links(markdown: str, source_dir: Path, destination_dir: Path) -> str:
    replacements = []
    for match in LINK_RE.finditer(markdown):
        target = match.group(2)
        parsed = urlsplit(target)
        if parsed.scheme or target.startswith('//') or not parsed.path:
            continue
        source = (source_dir / unquote(parsed.path)).resolve()
        relative = os.path.relpath(source, destination_dir.resolve()).replace(os.sep, '/')
        replacements.append((match.span(2), relative + (f'#{parsed.fragment}' if parsed.fragment else '')))
    for (start, end), replacement in sorted(replacements, reverse=True):
        markdown = markdown[:start] + replacement + markdown[end:]
    return markdown


def _read_context(root: Path) -> dict:
    paths = _paths(root)
    context = _load_json(paths['context'])
    if context is None:
        raise ValueError(f'learning records are not initialized for {root}')
    return context


def _append_jsonl(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        stream.write((json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())


def initialize_run(run_path, parent_run=None) -> dict:
    """Create sidecar learning records without changing production run records."""
    root = _run_root(run_path)
    paths = _paths(root)
    run = _load_json(root / 'run.json', {})
    run_id = str(run.get('run_id') or root.name)
    parent_root = _run_root(parent_run) if parent_run else None
    if parent_root is None and run.get('parent_round'):
        candidate = Path(run['parent_round'])
        if candidate.exists():
            parent_root = _run_root(candidate)

    if paths['context'].is_file():
        context = _load_json(paths['context'], {})
        if parent_root and context.get('parent_run') != str(parent_root):
            raise ValueError('learning context already exists with a different parent run')
        return {'status': 'EXISTS', 'run': str(root), 'report': str(paths['report'])}
    if paths['learning'].exists() and any(paths['learning'].iterdir()):
        raise ValueError('learning directory has files but no context.json; preserve it and recover manually before initializing')

    parent_report = None
    parent_report_hash = None
    parent_context = {}
    if parent_root:
        parent_paths = _paths(parent_root)
        if parent_paths['context'].is_file():
            parent_context = _load_json(parent_paths['context'], {})
        if parent_paths['report'].is_file():
            parent_report = parent_paths['report'].read_text(encoding='utf-8')
            parent_report_hash = _sha(parent_report.encode('utf-8'))

    case_id = parent_context.get('case_id') or run_id
    if parent_report:
        parent_report = _rebase_links(parent_report, parent_root / 'learning', paths['learning'])
        initial_report = (
            parent_report.rstrip() +
            f'\n\n---\n\n## Continued run: {run_id}\n\n'
            f'- Case ID: `{case_id}`\n- Run ID: `{run_id}`\n'
            '- Outcome: pending\n- New observations and feedback: pending\n'
            '- Candidate knowledge: none recorded yet\n'
        )
    else:
        initial_report = (
            '# Run learning report\n\n'
            f'- Case ID: `{case_id}`\n- Run ID: `{run_id}`\n'
            '- Outcome: pending\n\n'
            '## Run record\n\nPending task completion.\n\n'
            '## User feedback and changes\n\nNone recorded yet.\n\n'
            '## Knowledge read and applied\n\nNone recorded yet.\n\n'
            '## Candidate knowledge\n\nNo candidates recorded yet.\n'
        )

    paths['learning'].mkdir(parents=True, exist_ok=True)
    paths['history'].mkdir(exist_ok=True)
    paths['pending'].mkdir(exist_ok=True)
    _atomic_write(paths['report'], initial_report.encode('utf-8'))
    paths['events'].touch(exist_ok=True)
    paths['usage'].touch(exist_ok=True)
    report_hash = _sha(initial_report.encode('utf-8'))
    context = {
        'schema_version': 1,
        'case_id': case_id,
        'run_id': run_id,
        'parent_run': str(parent_root) if parent_root else None,
        'ancestor_runs': list(dict.fromkeys(
            (parent_context.get('ancestor_runs') or []) + ([str(parent_root)] if parent_root else []))),
        'parent_report_sha256': parent_report_hash,
        'created_at': _now(),
        'report_version': 0,
        'report_sha256': report_hash,
        'report_status': 'pending',
        'library_version_at_start': _load_json(KNOWLEDGE_ROOT / 'library.json', {}).get('version', 0),
    }
    _atomic_write(paths['context'], _json_bytes(context))
    return {'status': 'INITIALIZED', 'run': str(root), 'report': str(paths['report']),
            'parent_run': str(parent_root) if parent_root else None}


def record_checkpoint(run_path, stage: str, status: str, note: str | None = None,
                      result_paths=None, event_id: str | None = None) -> dict:
    path = Path(run_path).expanduser().resolve()
    root = path.parent if path.name == 'run.json' else path
    paths = _paths(root)
    if not paths['context'].is_file():
        return {'status': 'SKIPPED', 'reason': 'learning records not initialized'}
    event = {
        'event_id': event_id or str(uuid.uuid4()),
        'created_at': _now(),
        'stage': str(stage),
        'status': str(status),
        'note': note,
        'result_paths': result_paths or {},
    }
    if event_id:
        for line in paths['events'].read_text(encoding='utf-8').splitlines():
            try:
                if json.loads(line).get('event_id') == event_id:
                    return {'status': 'EXISTS', 'event_id': event_id}
            except json.JSONDecodeError:
                continue
    _append_jsonl(paths['events'], event)
    return {'status': 'RECORDED', 'event_id': event['event_id']}


def record_knowledge_usage(run_path, knowledge_id: str, action: str, outcome: str | None = None) -> dict:
    if action not in {'read', 'applied', 'skipped'}:
        raise ValueError('knowledge action must be read, applied, or skipped')
    root = _run_root(run_path)
    paths = _paths(root)
    context = _read_context(root)
    _append_jsonl(paths['usage'], {
        'created_at': _now(), 'knowledge_id': knowledge_id, 'action': action,
        'outcome': outcome, 'library_version': _load_json(KNOWLEDGE_ROOT / 'library.json', {}).get('version', 0),
    })
    return {'status': 'RECORDED', 'run_id': context['run_id'], 'knowledge_id': knowledge_id, 'action': action}


def _archive_report(paths: dict, context: dict, current: bytes) -> tuple[int, Path]:
    version = int(context.get('report_version', 0)) + 1
    path = paths['history'] / f'report-v{version:04d}-{_sha(current)[:8]}.md'
    if not path.exists():
        _atomic_write(path, current)
    return version, path


def save_report(run_path, draft_path, outcome: str, resolve_conflict: bool = False) -> dict:
    if outcome not in OUTCOMES:
        raise ValueError('outcome must be completed, completed_with_issues, failed, paused, or interrupted')
    root = _run_root(run_path)
    paths = _paths(root)
    context = _read_context(root)
    if not paths['report'].is_file():
        raise FileNotFoundError(f'learning report is missing: {paths["report"]}')
    draft_path = Path(draft_path).expanduser().resolve()
    draft = draft_path.read_bytes()
    if not draft.strip():
        raise ValueError('report draft must not be empty')
    current = paths['report'].read_bytes()
    current_hash = _sha(current)
    baseline_hash = context.get('report_sha256')
    conflict_hash = context.get('conflict_report_sha256')

    if (not resolve_conflict and context.get('report_status') != 'conflict'
            and current_hash == _sha(draft) and current_hash != baseline_hash):
        # Recover a save that replaced report.md but stopped before context.json
        # was updated. Reuse the archived baseline when that write completed.
        version = int(context.get('report_version', 0)) + 1
        archived = paths['history'] / f'report-v{version:04d}-{baseline_hash[:8]}.md'
        if not archived.is_file():
            version, archived = _archive_report(paths, context, current)
        context.update(report_version=version, report_sha256=current_hash, report_status=outcome,
                       last_outcome=outcome, last_archive=str(archived.relative_to(root)))
        _atomic_write(paths['context'], _json_bytes(context))
        return {'status': 'SAVED', 'outcome': outcome, 'report': str(paths['report']),
                'history': str(archived), 'report_version': version, 'recovered': True}

    if resolve_conflict:
        if context.get('report_status') != 'conflict':
            raise ValueError('there is no report conflict to resolve')
        if current_hash != conflict_hash:
            raise ValueError('report changed again during conflict resolution; reread and merge the latest file')
    elif context.get('report_status') == 'conflict' or current_hash != baseline_hash:
        if (context.get('report_status') == 'conflict' and current_hash == conflict_hash
                and context.get('pending_report')):
            pending_path = root / context['pending_report']
            if pending_path.is_file() and _sha(pending_path.read_bytes()) == _sha(draft):
                return {'status': 'CONFLICT', 'report': str(paths['report']), 'pending_report': str(pending_path),
                        'preserved_report_sha256': current_hash}
        version, archived = _archive_report(paths, context, current)
        pending_path = paths['pending'] / f'report-v{version:04d}-{_sha(draft)[:8]}.md'
        if not pending_path.exists():
            _atomic_write(pending_path, draft)
        context.update(report_version=version, report_status='conflict', conflict_report_sha256=current_hash,
                       pending_report=str(pending_path.relative_to(root)), last_archive=str(archived.relative_to(root)))
        _atomic_write(paths['context'], _json_bytes(context))
        return {'status': 'CONFLICT', 'report': str(paths['report']), 'pending_report': str(pending_path),
                'preserved_report_sha256': current_hash}

    version, archived = _archive_report(paths, context, current)
    # Recheck immediately before replacement so an edit made while the draft was prepared is not lost.
    if _sha(paths['report'].read_bytes()) != current_hash:
        raise ValueError('report changed while saving; reread and merge the latest file')
    _atomic_write(paths['report'], draft)
    context.update(report_version=version, report_sha256=_sha(draft), report_status=outcome,
                   last_outcome=outcome, last_archive=str(archived.relative_to(root)))
    context.pop('conflict_report_sha256', None)
    context.pop('pending_report', None)
    _atomic_write(paths['context'], _json_bytes(context))
    return {'status': 'SAVED', 'outcome': outcome, 'report': str(paths['report']),
            'history': str(archived), 'report_version': version}


def report_status(run_path) -> dict:
    root = _run_root(run_path)
    paths = _paths(root)
    context = _read_context(root)
    current_hash = _sha(paths['report'].read_bytes()) if paths['report'].is_file() else None
    return {
        'run_id': context.get('run_id'), 'case_id': context.get('case_id'),
        'report': str(paths['report']), 'report_status': context.get('report_status'),
        'report_changed_since_save': current_hash != context.get('report_sha256'),
        'pending_report': str(root / context['pending_report']) if context.get('pending_report') else None,
        'parent_run': context.get('parent_run'),
    }


def _candidate_blocks(text: str) -> dict[str, tuple[str, str]]:
    blocks = {}
    for match in CANDIDATE_RE.finditer(text):
        candidate_id, state, body = match.groups()
        if candidate_id in blocks:
            raise ValueError(f'duplicate candidate ID in report: {candidate_id}')
        blocks[candidate_id] = (state, body.strip())
    return blocks


def _safe_local_link(target: str, report_dir: Path, allowed_roots):
    target = target.strip().replace('\\', '/')
    parsed = urlsplit(target)
    if parsed.scheme in {'http', 'https', 'mailto'} or target.startswith('//') or not parsed.path:
        return None
    if parsed.scheme:
        raise ValueError(f'unsupported evidence link scheme: {target}')
    relative = Path(unquote(parsed.path))
    if relative.is_absolute():
        raise ValueError(f'knowledge evidence links must be relative: {target}')
    source = (report_dir / relative).resolve()
    if not any(source == allowed or allowed in source.parents for allowed in allowed_roots):
        raise ValueError(f'evidence link escapes the run folder: {target}')
    if not source.is_file():
        raise FileNotFoundError(f'candidate evidence file not found: {target}')
    return source, parsed.fragment


def _store_evidence(store: Path, source: Path) -> Path:
    data = source.read_bytes()
    digest = _sha(data)
    # Reuse the existing file type even if a later report names the bytes differently.
    target = next(iter(sorted(store.glob(f'{digest}.*'))), None)
    if target is not None:
        if target.read_bytes() != data:
            raise ValueError(f'knowledge evidence is damaged: {target.name}')
        return target
    suffix = source.suffix.lower()
    if not re.fullmatch(r'\.[a-z0-9]{1,16}', suffix):
        suffix = '.bin'
    target = store / f'{digest}{suffix}'
    _atomic_write(target, data)
    return target


def _candidate_conflict(body: str) -> str | None:
    match = re.search(r'^\*\*Conflict check:\*\*\s*(.+?)\s*$', body, re.MULTILINE | re.IGNORECASE)
    if not match:
        raise ValueError('candidate must include **Conflict check:** none or a description')
    value = match.group(1).strip()
    if value.casefold() in {'none', '无', '未发现'}:
        return None
    return value


def _candidate_field(body: str, field: str) -> str:
    match = re.search(r'^\*\*' + re.escape(field) + r':\*\*\s*(.+?)\s*$', body, re.MULTILINE | re.IGNORECASE)
    if not match:
        raise ValueError(f'candidate must include **{field}:**')
    return re.sub(r'\s+', ' ', match.group(1)).strip()


def _candidate_title(candidate_id: str, body: str) -> str:
    match = re.search(r'^#{2,4}\s+(?:Candidate\s+)?' + re.escape(candidate_id) + r'\s*[|—:-]?\s*(.*)$', body, re.MULTILINE | re.IGNORECASE)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return candidate_id


def _replace_index_row(index_text: str, candidate_id: str, row: str) -> str:
    if INDEX_START not in index_text or INDEX_END not in index_text:
        raise ValueError('knowledge index is missing its published-entries markers')
    before, remainder = index_text.split(INDEX_START, 1)
    old_rows, after = remainder.split(INDEX_END, 1)
    rows = [line for line in old_rows.splitlines() if line.strip()]
    prefix = f'- [{candidate_id}]('
    rows = [line for line in rows if not line.startswith(prefix)]
    rows.append(row)
    rows.sort(key=lambda item: item.casefold())
    middle = '\n' + '\n'.join(rows) + '\n' if rows else '\n\n'
    return before + INDEX_START + middle + INDEX_END + after


def promote(run_path, candidate_ids: list[str], user_authorized: bool, skill_root=SKILL_ROOT) -> dict:
    if not user_authorized:
        raise ValueError('promotion requires an explicit current-user request; pass --user-authorized only for that request')
    if not candidate_ids:
        raise ValueError('select at least one candidate ID')
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError('candidate IDs must be unique')
    for candidate_id in candidate_ids:
        if not ID_RE.fullmatch(candidate_id):
            raise ValueError(f'invalid candidate ID: {candidate_id}')

    root = _run_root(run_path)
    paths = _paths(root)
    context = _read_context(root)
    report_data = paths['report'].read_bytes()
    report_text = report_data.decode('utf-8')
    report_hash = _sha(report_data)
    blocks = _candidate_blocks(report_text)
    missing = set(candidate_ids) - blocks.keys()
    if missing:
        raise ValueError(f'candidate ID not found in latest report: {sorted(missing)}')
    allowed_roots = [root.resolve()]
    allowed_roots.extend(Path(path).expanduser().resolve() for path in context.get('ancestor_runs', []))
    knowledge_root = Path(skill_root).expanduser().resolve() / 'references' / 'knowledge'
    index_path = knowledge_root / 'index.md'
    if not index_path.is_file():
        raise FileNotFoundError(f'knowledge index not found: {index_path}')

    # Validate all selected candidates and their evidence before writing any package files.
    prepared = []
    for candidate_id in candidate_ids:
        state, body = blocks[candidate_id]
        if state != 'selected':
            raise ValueError(f'{candidate_id} is not explicitly selected in the latest report (status={state})')
        for field in ('Stage', 'Problem', 'Applies when', 'Advice', 'Exceptions', 'Evidence', 'Source'):
            if not re.search(r'^\*\*' + re.escape(field) + r':\*\*\s*\S', body, re.MULTILINE | re.IGNORECASE):
                raise ValueError(f'{candidate_id} is missing **{field}:**')
        conflict = _candidate_conflict(body)
        prepared_links = []
        evidence_match = re.search(r'^\*\*Evidence:\*\*\s*(.*?)\s*$', body, re.MULTILINE | re.IGNORECASE)
        evidence_links = set()
        if evidence_match:
            evidence_links = {match.span() for match in LINK_RE.finditer(
                body, evidence_match.start(1), evidence_match.end(1))}
        valid_evidence_links = 0
        for match in LINK_RE.finditer(body):
            safe = _safe_local_link(match.group(2), paths['learning'], allowed_roots)
            if safe:
                source, fragment = safe
                prepared_links.append((match.span(2), source, fragment))
                if match.span() in evidence_links:
                    valid_evidence_links += 1
        if not valid_evidence_links:
            raise ValueError(f'{candidate_id} must include at least one valid local evidence link')
        prepared.append((candidate_id, body, conflict, prepared_links, _sha(body.encode('utf-8'))))

    from knowledge_brief import update_brief
    quick_path = knowledge_root / 'quick-reference.md'
    quick_text = quick_path.read_text(encoding='utf-8') if quick_path.exists() else ''
    index_text = index_path.read_text(encoding='utf-8')
    if not quick_text and '](entries/' in index_text:
        raise ValueError('restore the current quick-reference.md before updating an existing library')
    changed_quick = set()
    for candidate_id, body, conflict, _, _ in prepared:
        updated = update_brief(quick_text, candidate_id, _candidate_field(body, 'Quick'), conflict)
        if updated != quick_text:
            changed_quick.add(candidate_id)
            quick_text = updated

    knowledge_root.mkdir(parents=True, exist_ok=True)
    entries_root = knowledge_root / 'entries'
    evidence_store = knowledge_root / 'evidence' / 'sha256'
    history_root = knowledge_root / 'history'
    library_path = knowledge_root / 'library.json'
    if INDEX_START not in index_text or INDEX_END not in index_text:
        raise ValueError('knowledge index is missing its published-entries markers')
    original_index_text = index_text
    library = _load_json(library_path, {'schema_version': 1, 'version': 0})
    library_entries = library.setdefault('entries', {})
    publication_log = knowledge_root / 'publications.jsonl'
    logged_hashes = {}
    if publication_log.is_file():
        for line in publication_log.read_text(encoding='utf-8').splitlines():
            try:
                row = json.loads(line)
                logged_hashes.setdefault(row.get('candidate_id'), set()).add(row.get('candidate_sha256'))
            except json.JSONDecodeError:
                continue
    results = []

    for candidate_id, body, conflict, links, candidate_hash in prepared:
        entry_path = entries_root / f'{candidate_id}.md'
        current_entry = entry_path.read_bytes() if entry_path.is_file() else None
        current_metadata = {}
        if current_entry:
            header = current_entry.decode('utf-8').split('---', 2)
            if len(header) >= 3:
                for line in header[1].splitlines():
                    if ':' in line:
                        key, value = line.split(':', 1)
                        current_metadata[key.strip()] = value.strip().strip('"')
            if current_metadata.get('candidate_sha256') == candidate_hash:
                stage = _candidate_field(body, 'Stage')
                applies_when = _candidate_field(body, 'Applies when')
                title = _candidate_title(candidate_id, body)
                label = '冲突待处理' if conflict else '已发布'
                row = f'- [{candidate_id}](entries/{candidate_id}.md) — {title} | stage: {stage} | applies: {applies_when[:180]} | {label}'
                existing_row = row in index_text.splitlines()
                index_text = _replace_index_row(index_text, candidate_id, row)
                registry_current = library_entries.get(candidate_id) == candidate_hash
                log_current = candidate_hash in logged_hashes.get(candidate_id, set())
                complete = existing_row and registry_current and log_current and candidate_id not in changed_quick
                status = 'ALREADY_PUBLISHED' if complete else 'RECONCILED'
                # A prior process may have written the entry but stopped before
                # updating the registry. Complete that publication on retry.
                library_entries[candidate_id] = candidate_hash
                results.append({'candidate_id': candidate_id, 'status': status, 'entry': str(entry_path)})
                continue
            archived_entry = history_root / f'{candidate_id}-{current_metadata.get("candidate_sha256", _sha(current_entry)[:12])}.md'
            archived_entry.parent.mkdir(parents=True, exist_ok=True)
            if not archived_entry.exists():
                _atomic_write(archived_entry, current_entry)

        rewritten = body
        replacements = []
        for span, source, fragment in links:
            target = _store_evidence(evidence_store, source)
            relative_target = Path('..') / target.relative_to(knowledge_root)
            replacements.append((span, quote(relative_target.as_posix(), safe='/._-') + (f'#{fragment}' if fragment else '')))
        for (start, end), replacement in sorted(replacements, reverse=True):
            rewritten = rewritten[:start] + replacement + rewritten[end:]

        status = 'conflict' if conflict else 'published'
        title = _candidate_title(candidate_id, body)
        frontmatter = (
            '---\n'
            f'candidate_id: {candidate_id}\n'
            f'source_run_id: {context["run_id"]}\n'
            f'source_report_sha256: {report_hash}\n'
            f'candidate_sha256: {candidate_hash}\n'
            f'status: {status}\n'
            '---\n\n'
        )
        _atomic_write(entry_path, (frontmatter + rewritten.rstrip() + '\n').encode('utf-8'))
        label = '冲突待处理' if conflict else '已发布'
        stage = _candidate_field(body, 'Stage')
        applies_when = _candidate_field(body, 'Applies when')
        row = f'- [{candidate_id}](entries/{candidate_id}.md) — {title} | stage: {stage} | applies: {applies_when[:180]} | {label}'
        index_text = _replace_index_row(index_text, candidate_id, row)
        library_entries[candidate_id] = candidate_hash
        results.append({'candidate_id': candidate_id, 'status': 'PUBLISHED_WITH_CONFLICT' if conflict else 'PUBLISHED',
                        'entry': str(entry_path), 'conflict': conflict})

    index_changed = index_text != original_index_text
    registry_changed = library_entries != _load_json(library_path, {'entries': {}}).get('entries', {})
    if index_changed or registry_changed or changed_quick:
        library['schema_version'] = 1
        library['version'] = int(library.get('version', 0)) + 1
        library['updated_at'] = _now()
        if index_changed:
            _atomic_write(index_path, index_text.encode('utf-8'))
        if changed_quick:
            _atomic_write(quick_path, quick_text.encode('utf-8'))
        _atomic_write(library_path, _json_bytes(library))
    for result, candidate_row in zip(results, prepared):
        candidate_id, body, conflict, links, candidate_hash = candidate_row
        if candidate_hash in logged_hashes.get(candidate_id, set()):
            continue
        _append_jsonl(publication_log, {
            'created_at': _now(), 'candidate_id': candidate_id, 'candidate_sha256': candidate_hash,
            'source_run_id': context['run_id'], 'source_report_sha256': report_hash,
            'library_version': _load_json(library_path, {'version': 0})['version'],
            'status': result['status'],
        })
    return {'status': 'PROMOTED', 'library_version': _load_json(library_path, {'version': 0})['version'],
            'results': results}


def _add_run_argument(parser):
    parser.add_argument('--run', required=True, help='run directory or its run.json')


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('init', help='initialize run-local learning sidecars')
    _add_run_argument(p)
    p.add_argument('--parent-run')
    p = sub.add_parser('checkpoint', help='record a factual stage checkpoint')
    _add_run_argument(p)
    p.add_argument('--stage', required=True)
    p.add_argument('--status', required=True)
    p.add_argument('--note')
    p.add_argument('--event-id')
    p.add_argument('--result-path', action='append', default=[])
    p = sub.add_parser('report', help='save a report draft, preserving user edits and history')
    _add_run_argument(p)
    p.add_argument('--draft', required=True)
    p.add_argument('--outcome', choices=sorted(OUTCOMES), required=True)
    p.add_argument('--resolve-conflict', action='store_true', help='save a merged draft after rereading current and pending reports')
    p = sub.add_parser('status', help='read report and pending-merge status')
    _add_run_argument(p)
    p = sub.add_parser('log-knowledge', help='record a knowledge item read or applied during this run')
    _add_run_argument(p)
    p.add_argument('--id', dest='knowledge_id', required=True)
    p.add_argument('--action', choices=['read', 'applied', 'skipped'], required=True)
    p.add_argument('--outcome')
    p = sub.add_parser('promote', help='publish selected report candidates into this skill package')
    _add_run_argument(p)
    p.add_argument('--candidate-id', action='append', required=True)
    p.add_argument('--skill-root', default=str(SKILL_ROOT))
    p.add_argument('--user-authorized', action='store_true', help='set only after an explicit current-user request to publish')
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == 'init':
            result = initialize_run(args.run, args.parent_run)
        elif args.command == 'checkpoint':
            result = record_checkpoint(args.run, args.stage, args.status, args.note,
                                      {'paths': args.result_path}, args.event_id)
        elif args.command == 'report':
            result = save_report(args.run, args.draft, args.outcome, args.resolve_conflict)
        elif args.command == 'status':
            result = report_status(args.run)
        elif args.command == 'log-knowledge':
            result = record_knowledge_usage(args.run, args.knowledge_id, args.action, args.outcome)
        elif args.command == 'promote':
            result = promote(args.run, args.candidate_id, args.user_authorized, args.skill_root)
        else:
            raise ValueError(f'unknown command: {args.command}')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get('status') != 'CONFLICT' else 2
    except (ValueError, KeyError, FileNotFoundError, json.JSONDecodeError) as exc:
        raise SystemExit('Learning workflow error: ' + str(exc)) from exc


if __name__ == '__main__':
    raise SystemExit(main())
