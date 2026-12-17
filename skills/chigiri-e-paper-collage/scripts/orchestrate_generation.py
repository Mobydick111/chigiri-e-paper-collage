#!/usr/bin/env python3
"""v16: pure artwork → model guide edit → reviewed geometry → real paper."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from workflow_timing import sample, capture_run, root_for_request, annotate
from run_recording import mode_for_init, mode_for_run
_PROCESS_TIMING_START = sample()
import joint_workflow as joint


_OUTPUT_CHOICES = ('summary', 'full')
_INSPECT_SECTIONS = ('status', 'pieces', 'piece')


def _add_output_argument(parser: argparse.ArgumentParser, *, suppress_default: bool = True) -> None:
    """Add the compact/full output switch to a command parser.

    The root parser owns the default so ``--output full init ...`` and
    ``init ... --output full`` both work.  Subparsers suppress their default to
    avoid resetting a value supplied before the subcommand.
    """
    kwargs = {'choices': _OUTPUT_CHOICES, 'dest': 'output',
              'help': 'stdout format (default: summary; full preserves the full result)'}
    if suppress_default:
        kwargs['default'] = argparse.SUPPRESS
    else:
        kwargs['default'] = 'summary'
    parser.add_argument('--output', **kwargs)
    parser.add_argument('--verbose', action='store_true', default=argparse.SUPPRESS if suppress_default else False,
                        help='emit per-piece progress and engine events on stderr')


def _json_value(value):
    """Return a JSON-safe value without expanding large evidence records."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    return str(value)


def _iter_paths(value, *, prefix=''):
    """Collect result paths while keeping the summary small and deterministic."""
    paths = {}
    if isinstance(value, dict):
        for key, child in value.items():
            key = str(key)
            child_prefix = f'{prefix}.{key}' if prefix else key
            if isinstance(child, (str, Path)) and (key in {
                    'path', 'report', 'final', 'version', 'piece_plan', 'viewer', 'atlas',
                    'image', 'output', 'prompt', 'request', 'evidence'} or
                    key.endswith('_path')):
                paths[child_prefix] = str(child)
            elif isinstance(child, (dict, list, tuple)):
                paths.update(_iter_paths(child, prefix=child_prefix))
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list, tuple)):
                paths.update(_iter_paths(child, prefix=f'{prefix}[{index}]'))
    return paths


def _issue_count(value) -> int:
    """Count disclosed issue records once, without printing evidence payloads.

    A report often contains both ``issues`` and a failure status for the same
    problem.  Count an explicit issue collection in preference to its nested
    status fields, then recurse through the remaining report sections.
    """
    issue_keys = {'remaining_issues', 'issues', 'warnings', 'errors',
                  'material_issues', 'source_issues'}

    def walk(node):
        if isinstance(node, dict):
            explicit = 0
            for key, child in node.items():
                if str(key).lower() not in issue_keys:
                    continue
                if isinstance(child, (list, tuple, set)):
                    explicit += len(child)
                elif child:
                    explicit += 1
            if explicit:
                return explicit + sum(walk(child) for key, child in node.items()
                                      if str(key).lower() not in issue_keys
                                      and isinstance(child, (dict, list, tuple)))
            status = node.get('status')
            count = 1 if isinstance(status, str) and status.upper() in {'FAIL', 'FAILED', 'ERROR'} else 0
            return count + sum(walk(child) for child in node.values()
                               if isinstance(child, (dict, list, tuple)))
        if isinstance(node, (list, tuple)):
            return sum(walk(child) for child in node)
        return 0

    return walk(value)


_NEXT_STEPS = {
    'SOURCE_RETURN_READY': 'open the page once in the default browser at task delivery',
    'AWAITING_STAMP_IMAGE': 'send the frozen prompt to the selected backend; check the small left seal and the handwritten date beside it',
    'STAMP_COMPOSED': 'inspect the signed PNG at delivery size and provide the signed PNG and its source-return page',
    'AWAITING_V2_MASK_REVIEW': 'inspect the reference overlay and stacked masks; review-geometry before selecting materials',
    'AWAITING_SUBJECT_BRIEF': 'complete subject-brief.json, then prepare artwork or register an explicitly supplied final reference',
    'AWAITING_REFERENCE': 'execute the frozen request with call accounting, then record-image or record-failure',
    'AWAITING_REFERENCE_REVIEW': 'obtain a fresh image-only independent reading, then review the reference',
    'RESELECT_SUBJECT': 'choose a different candidate (a new scene for a named subject), show its two paragraphs, update the brief and prepare',
    'RETRY_REFERENCE': 'next-round with bound feedback after a reviewed failure; prepare after a provider failure',
    'READY_FOR_GUIDE': 'prepare-guide using the approved original artwork',
    'AWAITING_GUIDE': 'record-guide or record-guide-failure',
    'AWAITING_GUIDE_REVIEW': 'review-guide against the unchanged artwork',
    'RETRY_GUIDE': 'prepare-guide; retain the approved artwork',
    'READY_FOR_OUTLINE': 'outline-extract',
    'AWAITING_GEOMETRY_REVIEW': 'inspect the reference overlay, use geometry-fix for located corrections, then outline-import',
    'AWAITING_LOCAL_MASK_REVIEW': 'compare both new mask views to the reviewed original before review-geometry',
    'READY_FOR_MATERIAL_SEARCH': 'inspect material-atlas, specify key frames and group roles, then search-materials',
    'AWAITING_MATERIAL_REVIEW': 'review material candidates',
    'AWAITING_MATERIAL_SELECTION': 'inspect framing sheets and actual cuts, preview changes with plan-materials, then choose-materials with exact IDs and frame numbers',
    'NEEDS_VISUAL_REVIEW': 'inspect planned actual cuts, then choose-materials with explicit exact candidate IDs',
    'NEEDS_CANDIDATE_EXPANSION': 'expand candidates for empty/conflicting pieces; retain unaffected stock',
    'NEEDS_MATERIAL_REVISION': 'revise framing or permitted materials within the reviewed cuts, then search-materials',
    'MATERIAL_SOURCES_EXTENDED': 'search-materials with the new allowed crop ledger',
    'ALLOCATION_CONFLICT': 'choose non-conflicting candidates or revise framing',
    'READY_FOR_ASSEMBLY': 'assemble the Agent-selected piece plan',
    'NEEDS_FINE_REVISION': 'perform a focused revision; preserve the previous best',
    'AWAITING_FINAL_REVIEW': 'inspect the delivery framing and small details; reframe if needed, then review-final',
    'NEEDS_AGENT_VISUAL_REVIEW': 'review material candidates',
    'NEEDS_NEXT_ROUND': 'carry the actual result and issues into next-round; regenerate or locally edit, then recheck',
    'DIAGNOSTIC_UNVERIFIED': 'keep the unverified assembly locally and use it to guide next-round',
    'RESULT_SHARED': 'keep the local result and its recorded stage and issues for review or repair',
    'PASS': 'done',
    'COMPLETED': 'done',
    'COMPLETED_WITH_ISSUES': 'review disclosed issues',
    'FAILED': 'inspect the recorded failure before retrying',
    'SELECT_BEST_AVAILABLE': 'compare all existing results, select-best the strongest, carry its actual issues and continue downstream',
}

# These optional commands act on a finished delivery. Their records live in
# the stamp attempt, so running them must not reopen the base learning report.
_STAMP_COMMANDS = ('prepare-stamp', 'apply-stamp')


def _bounded_summary(summary):
    """Keep stdout below 8 KiB without turning paths into invalid strings."""
    def size():
        return len(json.dumps(summary, ensure_ascii=False, indent=2).encode('utf-8')) + 1

    def shorten(value):
        if isinstance(value, dict):
            for key, child in list(value.items()):
                if isinstance(child, (dict, list)):
                    shorten(child)
                elif isinstance(child, str) and key in {'description', 'reason', 'message', 'note'} and len(child) > 256:
                    value[key] = child[:253] + '...'
        elif isinstance(value, list):
            for child in value:
                shorten(child)

    shorten(summary)
    if size() <= 8192:
        return summary
    summary.update(truncated=True, full_output_hint='Use --output full for the complete requested result.')
    for key in ('conflicting_piece_ids', 'empty_piece_ids', 'unchecked_piece_ids',
                'lock_blocked_piece_ids', 'packing_unresolved_piece_ids', 'limited_piece_ids', 'trial_actions'):
        if size() > 8192 and key in summary:
            summary.pop(key)
    for key in list(summary.get('result_paths', {}))[::-1]:
        if size() <= 8192:
            break
        if key != 'run':
            del summary['result_paths'][key]
    while size() > 8192 and summary.get('pieces'):
        summary['pieces'].pop()
        summary['omitted_pieces'] = summary.get('omitted_pieces', 0) + 1
    for key in list(summary.get('piece', {}))[::-1]:
        if size() <= 8192:
            break
        if key != 'id':
            del summary['piece'][key]
    if size() > 8192:
        summary.pop('filter', None)
    if size() > 8192 and summary.get('pieces'):
        summary['pieces'] = [{'id': row.get('id')} for row in summary['pieces'] if isinstance(row, dict)]
    if size() > 8192 and summary.get('piece'):
        piece_id = summary['piece'].get('id')
        summary['piece'] = {'id': piece_id} if piece_id is not None else {}
    if size() > 8192:
        paths = summary.get('result_paths', {})
        run_path = paths.get('run') if isinstance(paths, dict) else None
        # A pathological caller can provide a single enormous path.  Keeping
        # it verbatim would violate the stdout contract, so retain it only
        # when it still fits comfortably; ``--output full`` remains the
        # authoritative way to retrieve the complete path payload.
        summary['result_paths'] = {'run': run_path} if run_path and len(str(run_path)) <= 1024 else {}
    # The contract is a hard stdout bound even when a caller supplies an
    # unusually long path.  Keep the required status and next action intact.
    if size() > 8192:
        summary.pop('pieces', None)
        summary.pop('piece', None)
    if size() > 8192:
        summary['next_step'] = str(summary.get('next_step', 'inspect the run'))[:160]
    return summary


def _summary(command: str, result, run_path: Path) -> dict:
    """Build the bounded stdout contract used by all production commands."""
    payload = result if isinstance(result, dict) else {'result': result}
    status = payload.get('status')
    run_file = run_path / 'run.json' if run_path.is_dir() else run_path
    run = {}
    if run_file.is_file():
        try:
            run = joint.read(run_file)
        except (OSError, ValueError, json.JSONDecodeError):
            run = {}
    status = status or run.get('status') or 'UNKNOWN'
    paths = _iter_paths(payload)
    truncated_paths = len(paths) > 64
    if truncated_paths:
        paths = dict(list(paths.items())[:64])
    if run_file.is_file():
        paths.setdefault('run', str(run_file))
    next_step = payload.get('next_step') or payload.get('next_action')
    if run.get('artwork_route') == 'album-v2':
        album_steps = {
            'RETRY_REFERENCE': 'prepare the retry in this run using the reviewed correction or the frozen original inputs',
            'READY_FOR_OUTLINE': 'read the seven phases and check visible thickness before outline-extract with the independent subject mask',
            'READY_FOR_MATERIAL_SEARCH': 'use reviewed masks; register original source windows and inspect material-atlas before search-materials',
            'NEEDS_MATERIAL_REVISION': next_step or 'adjust authorized material windows or choices on the reviewed masks',
            'NEEDS_GEOMETRY_REVISION': 'inspect the coverage report and adjust edge protection on the reviewed masks',
            'DIAGNOSTIC_UNVERIFIED': 'keep this diagnosis separate and repair the affected material choices',
            'AWAITING_MATERIAL_SELECTION': 'compare framing sheets and native cuts, then choose-materials with exact IDs and frames for independent trial review',
            'ALLOCATION_CONFLICT': 'choose non-overlapping source windows for the affected locked pieces',
        }
        next_step = album_steps.get(status, next_step)
    if command == 'material-atlas':
        next_step = 'Inspect sheets and native crops. Specify key frames and supporting roles before search-materials.'
    if command == 'review-final' and status == 'PASS' and not next_step:
        next_step = 'build or verify source-return for task delivery, then open the page'
    summary = {
        'command': command,
        'status': status,
        'issue_count': payload.get('issue_count', len(set(payload.get('empty_piece_ids', [])) |
            set(payload.get('conflicting_piece_ids', []))) or _issue_count(payload)),
        'result_paths': paths,
        'next_step': next_step or _NEXT_STEPS.get(status, 'inspect the run status and recorded evidence'),
    }
    for key in ('geometry_status', 'allocation_status', 'solution_count', 'cache_hits', 'searched_piece_count',
                'coverage_precheck_status','material_binding_status','call_id','timing_error',
                'source_return','source_return_error','recording_mode','unassigned_subject_pixels',
                'filled_gap_pixels','changed_pixels','canvas','placement','quick_reference',
                'request_sha256','repairs_remaining'):
        if key in payload:
            summary[key] = payload[key]
    for key in ('empty_piece_ids', 'conflicting_piece_ids', 'unchecked_piece_ids',
                'lock_blocked_piece_ids', 'packing_unresolved_piece_ids', 'limited_piece_ids', 'affected_piece_ids',
                'directed_piece_ids', 'moved_piece_ids'):
        if key in payload:
            summary[key] = payload[key][:20]
            summary[key+'_count'] = len(payload[key])
    if payload.get('limited_piece_ids'):
        summary['next_step'] += ' Compare limited pieces in context, largest colour misses first. See grade_fit in the preview or plan.'
    if payload.get('request_sha256') and payload.get('issues'):
        summary['trial_actions'] = [dict(check=i['check'], piece_ids=i['piece_ids'][:10],
                                         action=i['action'][:160]) for i in payload['issues'][:5]]
    if payload.get('request_sha256') and payload.get('reader_id'):
        summary['reader_id'] = payload['reader_id'][:256]
    if payload.get('render_cache'):
        summary['render_cache'] = payload['render_cache']
    if payload.get('native_preview'):
        summary['native_preview'] = payload['native_preview']
    if run.get('reference_qualification'):
        summary['reference_qualification']=run['reference_qualification']
    if payload.get('budget'):
        summary['budget']=payload['budget']
    elif run.get('case_budget_record') and command not in _STAMP_COMMANDS:
        from case_budget import snapshot, attempt_scope
        summary['budget']=snapshot(run,attempt_scope(run_file.parent))
    if truncated_paths:
        summary['result_paths_truncated'] = True
    # An inspect query is already a bounded read-only view.  Keep its page or
    # selected piece in the summary so the default output remains useful while
    # still omitting candidate/evidence blobs.
    if command == 'inspect':
        if isinstance(payload.get('pieces'), list):
            summary.update({key: payload[key] for key in ('total', 'page', 'page_size', 'pages', 'filter') if key in payload})
            summary['pieces'] = payload['pieces'][:20]
            if len(payload['pieces']) > 20:
                summary['pieces_truncated'] = True
        if isinstance(payload.get('piece'), dict):
            summary['piece'] = {key: value for key, value in payload['piece'].items() if key != 'proposal'}
    return _bounded_summary(summary)


def _read_json_if(path: Path):
    if path.is_file():
        try:
            return joint.read(path)
        except (OSError, ValueError, json.JSONDecodeError):
            return None
    return None


def _find_artifact(root: Path, name: str):
    """Find a unique artifact; never silently inspect an arbitrary revision."""
    direct = root / name
    if direct.is_file():
        return direct
    # Search folders are intentionally separate from the run root.  Limit the
    # walk to the named artifact so evidence images and candidate blobs are not
    # loaded merely to answer an index query.
    try:
        paths = [path for path in root.rglob(name) if path.is_file()]
        if len(paths) > 1:
            raise ValueError('multiple search artifacts found; pass inspect --piece-plan for the intended revision')
        return paths[0] if paths else None
    except OSError:
        return None


def _piece_index(root: Path, plan_path=None) -> list[dict]:
    """Build a compact piece index from existing run artifacts.

    Only per-piece metadata is returned; candidate and evidence payloads are
    excluded from stdout unless an explicit full piece query requests them.
    """
    rows: dict[str, dict] = {}

    def row_for(piece_id):
        key = str(piece_id)
        return rows.setdefault(key, {'id': key})

    run = _read_json_if(root / 'run.json') or {}
    version = _read_json_if(Path(run['current_version']) / 'layers.json') if run.get('current_version') else None
    if plan_path is None and version:
        plan_path = version.get('piece_plan', {}).get('path')
    plan_path = Path(plan_path) if plan_path else _find_artifact(root, 'allocated-piece-plan.json')
    if plan_path is None:
        plan_path = _find_artifact(root, 'proposal-piece-plan.json')
    plan = _read_json_if(plan_path) if plan_path else None
    if isinstance(plan, dict):
        for piece in plan.get('pieces', []):
            if not isinstance(piece, dict) or 'id' not in piece:
                continue
            row = row_for(piece['id'])
            for key in ('material_family', 'source_crop_id', 'grading_group', 'z', 'description'):
                if key in piece:
                    row[key] = piece[key]
            if piece.get('frozen_material'):
                row['material_status'] = 'allocated'

    report_path = (plan or {}).get('material_candidate_record', {}).get('path')
    report_path = Path(report_path) if report_path else _find_artifact(plan_path.parent if plan_path else root, 'material-candidates.json')
    report = _read_json_if(report_path) if report_path else None
    if isinstance(report, dict):
        allocation = report.get('allocation', {})
        selected = allocation.get('selected', {}) if isinstance(allocation, dict) else {}
        for piece_id, candidate in selected.items():
            row = row_for(piece_id)
            if isinstance(candidate, dict):
                row['candidate_id'] = candidate.get('id')
                if 'grade_fit' in candidate:
                    row['grade_fit'] = candidate['grade_fit']
                row['source_crop_id'] = candidate.get('source_crop_id', row.get('source_crop_id'))
                if candidate.get('evidence', {}).get('raw', {}).get('path'):
                    row['evidence_path'] = candidate['evidence']['raw']['path']
            row['material_status'] = 'selected'
        if report.get('status'):
            for row in rows.values():
                row.setdefault('search_status', report['status'])

    proposal_dir = (report_path.parent if report_path else plan_path.parent if plan_path else root) / 'proposal-records'
    if proposal_dir.is_dir():
        for path in sorted(proposal_dir.glob('*.json')):
            record = _read_json_if(path)
            if not isinstance(record, dict):
                continue
            piece_id = record.get('piece_id', path.stem)
            row = row_for(piece_id)
            row['proposal_record'] = str(path)
            candidates = record.get('candidates')
            if isinstance(candidates, list):
                row['candidate_count'] = len(candidates)
            if isinstance(record.get('diagnostics'), dict):
                diagnostics = record['diagnostics']
                row['diagnostic_status'] = diagnostics.get('status') or diagnostics.get('result')

    review_path = (plan or {}).get('material_candidate_review', {}).get('path')
    review = _read_json_if(Path(review_path)) if review_path else None
    for piece_id, assessment in (review or {}).get('pieces', {}).items():
        row = row_for(piece_id)
        row['review_status'] = assessment.get('status')
        row['issues'] = assessment.get('remaining_issues', [])
        row['issue_count'] = _issue_count(assessment)
    if isinstance(version, dict):
        for layer in version.get('layers', []):
            if not isinstance(layer, dict) or 'id' not in layer:
                continue
            row = row_for(layer['id'])
            row['family'] = layer.get('family')
            row['layer_path'] = layer.get('piece')
            row['render_status'] = 'rendered'

    return [rows[key] for key in sorted(rows, key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value))]


def inspect_run(run_path: Path, section='status', piece_id=None, filter_text=None, page=1, page_size=20, output='summary', piece_plan=None, issues_only=False) -> dict:
    """Read run state or a bounded piece index without changing any artifacts."""
    root, run = joint.load(run_path)
    if section == 'status':
        result = {
            'status': run.get('status'),
            'workflow': run.get('workflow'),
            'rules_version': run.get('rules_version'),
            'reference_mode': run.get('reference_mode'),
            'recording_mode': run.get('recording_mode', 'full'),
            'subject': run.get('subject'),
            'current_version': run.get('current_version'),
            'best_valid_version': run.get('best_valid_version'),
            'run': str(root / 'run.json'),
        }
        result['issue_count'] = _issue_count(run)
        from case_budget import snapshot, attempt_scope
        result['budget']=snapshot(run,attempt_scope(root))
        trial = run.get('trial_review')
        if trial and trial['status'] == run['status']:
            result.update(trial)
            return result
        if run.get('status') in ('NEEDS_NEXT_ROUND','NEEDS_FINE_REVISION','NEEDS_MATERIAL_REVISION') and run.get('iteration_checkpoint'):
            row=run['iteration_checkpoint'];path=Path(row['path'])
            if path.is_file() and joint.sha256(path)==row['sha256']:
                event=joint.read(path)
                if event['status'] == run['status']:
                    result['next_step']=event['next_action']
        return result

    rows = _piece_index(root, piece_plan)
    if issues_only:
        rows = [row for row in rows if row.get('issue_count') or row.get('review_status') in {'FAIL', 'REVISE', 'ACCEPTED_WITH_ISSUES'}]
    if filter_text:
        needle = str(filter_text).lower()
        rows = [row for row in rows if needle in json.dumps(row, ensure_ascii=False, sort_keys=True).lower()]
    if section == 'piece' or piece_id is not None:
        if piece_id is None:
            raise ValueError('inspect piece requires --piece-id')
        key = str(piece_id) if piece_id is not None else None
        matches = [row for row in rows if key is None or row.get('id') == key]
        if not matches:
            raise ValueError(f'piece not found: {key}')
        row = dict(matches[0])
        proposal = row.get('proposal_record')
        if proposal and output == 'full':
            detail = _read_json_if(Path(proposal))
            if detail is not None:
                row['proposal'] = detail
        row['run'] = str(root / 'run.json')
        return {'status': run.get('status'), 'piece': row}

    if page < 1 or page_size < 1:
        raise ValueError('page and page-size must be positive')
    total = len(rows)
    start = (page - 1) * page_size
    return {
        'status': run.get('status'),
        'total': total,
        'page': page,
        'page_size': page_size,
        'pages': (total + page_size - 1) // page_size if total else 0,
        'filter': filter_text,
        'pieces': rows[start:start + page_size],
        'run': str(root / 'run.json'),
    }

def build_parser():
    parser=argparse.ArgumentParser(description=__doc__)
    _add_output_argument(parser, suppress_default=False)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('init',help='Initialize a new joint-outline run; old runs require their snapshot')
    _add_output_argument(p)
    p.add_argument('--material-manifest',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--subject');p.add_argument('--backend',choices=['auto','chatgpt-imagegen','openai-api'],default='auto',help='Auto priority: agent built-in, user OpenAI API')
    p.add_argument('--unavailable-backend',action='append',default=[],choices=['chatgpt-imagegen','openai-api'],help='Skip an unavailable capability in auto selection; repeat as needed')
    p.add_argument('--orientation',choices=['auto','portrait','landscape'],default='auto');p.add_argument('--background',default='warm_white')
    p.add_argument('--continue-case',type=Path,help='continue the budget of an existing task; independent creations get a new case id')
    p.add_argument('--recording', choices=['compact','full'], help='recording mode for a new task (default: compact); continuations inherit it')
    p=sub.add_parser('select-best',help='Select existing stage evidence at a workflow quota and continue without user approval')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--assessment',type=Path,required=True)
    p=sub.add_parser('start-call',help='Account for a built-in model call immediately before invoking it; API calls account automatically')
    _add_output_argument(p)
    p.add_argument('--request',type=Path,required=True)
    for name,help_text in [('prepare','Freeze the route-specific artwork request'),('record-image','Bind the generated reference to its exact inputs'),('record-failure','Record an actual failed model call against its finite budget'),('review','Review reference subject, real material language and small details'),('prepare-guide','Freeze a model edit that traces the approved original artwork'),('record-guide','Bind the actual guide edit to its artwork and frozen request'),('record-guide-failure','Record an actual failed guide-edit model call'),('review-guide','Compare original art with the guide edit before extraction'),('outline-extract','Extract the frozen guide colour and completeness diagnostics'),('outline-import','Import reviewed ownership, critical features and ordered underlaps'),('outline-revise','Stage a motif-led local comparison on eligible reviewed artwork'),('search-materials','Propose native-scale original-source cuts, without approving them'),('plan-materials','Propose a complete stock-safe allocation for visual review'),('choose-materials','Request independent trial review, lock approved exact choices or reject proposals'),('assemble','Reuse verified paper assets, independently compose the version and check coverage'),('review-final','Accept, reject for revision, and explicitly select the best fine version')]:
        p=sub.add_parser(name,help=help_text);_add_output_argument(p);p.add_argument('--run',type=Path,required=True)
        if name in ['outline-extract','outline-import','outline-revise','search-materials','choose-materials','plan-materials']:p.add_argument('--output-dir',type=Path,required=True)
        if name in ['review','review-guide','review-final']:p.add_argument('--assessment',type=Path,required=True)
        if name in ['record-image','record-guide']:p.add_argument('--image',type=Path,required=True);p.add_argument('--attempt',type=int,required=True)
        if name in ['record-failure','record-guide-failure']:p.add_argument('--evidence',type=Path,required=True);p.add_argument('--attempt',type=int,required=True)
        if name=='outline-extract':p.add_argument('--subject-mask',type=Path)
        if name=='outline-import':p.add_argument('--plan',type=Path,required=True)
        if name in ('outline-import','outline-revise'):p.add_argument('--roles',type=Path,help='earlier contracts only. Supply v2 roles at search-materials')
        if name=='outline-revise':
            p.add_argument('--parent-plan',type=Path,required=True);p.add_argument('--revision',type=Path,required=True)
            p.add_argument('--prior-piece-plan',type=Path,help='earlier contracts only. V2 binds the comparison search_report in the revision')
        if name=='plan-materials':
            p.add_argument('--preview-choices',type=Path,help='Preview report_sha256 with exact candidate_ids or replace and optional allow_moves')
            p.add_argument('--search-report',type=Path,required=True);p.add_argument('--seconds',type=float,default=15.);p.add_argument('--seed',type=int,default=0)
        if name=='choose-materials':
            p.add_argument('--search-report',type=Path,required=True);p.add_argument('--decisions',type=Path,required=True)
        if name in ['search-materials','assemble']:p.add_argument('--piece-plan',type=Path,required=True)
        if name=='search-materials':p.add_argument('--roles',type=Path)
    p=sub.add_parser('review-trial',help='Record a fresh independent critique of the exact proposed selection')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--assessment',type=Path,required=True)
    p.add_argument('--reader-id',required=True,help='Actual independent agent identifier from the host')
    p=sub.add_parser('material-atlas',help='Inspect registered native crops on a coordinate sheet before choosing placements')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p=sub.add_parser('review-geometry',help='Review the reference overlay and stacked v2 masks before material selection')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--assessment',type=Path,required=True)
    p=sub.add_parser('reframe',help='Recompose the original paper layers at a new scale and offset on the delivery canvas')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--version',type=Path,help='assembled version to reframe (default: current version)')
    p.add_argument('--orientation',choices=['landscape','portrait'],help='change the delivery orientation')
    p.add_argument('--scale',type=float,help='uniform scale relative to the original assembled papers')
    p.add_argument('--offset',type=float,nargs=2,default=(0,0),metavar=('DX','DY'),
                   help='offset from the centered subject in delivery pixels')
    p=sub.add_parser('geometry-fix',help='Replay localized ownership corrections and export a reference overlay')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--edits',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p=sub.add_parser('register-reference',help='Use an explicitly supplied finished reference without a model artwork call')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p=sub.add_parser('preflight-coverage',help='Check actual local paper masks and retain verified edges for fine assembly')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--piece-plan',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p=sub.add_parser('prepare-reference-review',help='Create native artwork/source correspondence evidence, never visual approval')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--regions',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--trials',type=Path,help='Real-source local cut trials for broad, identity-bearing or suspicious regions')
    p=sub.add_parser('next-round',help='Earlier contracts only. Current v2 routes repair in the same run')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--assessment',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True);p.add_argument('--mode',choices=['regenerate','edit'],default='regenerate')
    p.add_argument('--image',type=Path);p.add_argument('--brief',type=Path);p.add_argument('--edit-annotations',type=Path)
    p=sub.add_parser('assemble-diagnostic',help='Render actual provisional material without granting qualification')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--search-report',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True);p.add_argument('--choices',type=Path)
    p=sub.add_parser('add-material-sources',help='Add allowed original-source crop regions without changing generation inputs')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--crops',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p=sub.add_parser('share-result',help='Export an inspected result locally with its actual stage and issues')
    _add_output_argument(p)
    p.add_argument('--image',type=Path,required=True);p.add_argument('--assessment',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--run',type=Path,help='run associated with this local export for the learning checkpoint')
    p=sub.add_parser('source-return',help='Build the delivery page where each paper flies back to its source photo')
    _add_output_argument(p)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--text',type=Path,required=True,help='story-text.json with title, lede, start, middle, end')
    p.add_argument('--version',type=Path,help='assembled versions/vNN folder; defaults to the selected best version')
    p.add_argument('--output-dir', type=Path,
                   help='fresh output folder. When omitted, reuse a verified page under VERSION or build in a fresh folder')
    p = sub.add_parser('prepare-stamp', help='Prepare a seal and handwritten date after delivery and user consent')
    _add_output_argument(p)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--text', required=True, help='Name or inscription supplied in the reply to the stamp offer')
    p.add_argument('--date', required=True, help='Completion date in the user’s timezone, YYYY.MM.DD')
    p.add_argument('--backend', choices=['chatgpt-imagegen', 'openai-api'])
    p = sub.add_parser('apply-stamp', help='Place the inspected seal and export the signed collage and source-return page')
    _add_output_argument(p)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--request', type=Path, required=True)
    p.add_argument('--image', type=Path, required=True, help='Actual image returned by the stamp generation call')
    p.add_argument('--xy', type=int, nargs=2, metavar=('X', 'Y'), required=True,
                   help='Top-left position of the cropped transparent stamp on the delivery canvas')
    p.add_argument('--width', type=int, required=True, help='Width in delivery pixels, preserving the aspect ratio')
    p = sub.add_parser('inspect', help='Read compact run status or a paginated piece index')
    _add_output_argument(p)
    p.add_argument('view', nargs='?', choices=_INSPECT_SECTIONS, help='status, pieces, or one piece')
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--section', choices=_INSPECT_SECTIONS, help='query section (overrides the positional view)')
    p.add_argument('--piece-id', '--id', dest='piece_id')
    p.add_argument('--piece-plan', type=Path, help='exact plan when search outputs are outside the run or have multiple revisions')
    p.add_argument('--issues-only', action='store_true', help='list pieces with recorded unresolved review issues')
    p.add_argument('--filter', dest='filter_text', help='case-insensitive metadata filter for piece index')
    p.add_argument('--page', type=int, default=1)
    p.add_argument('--page-size', type=int, default=20)
    return parser

def _execute(a):

    def learning_run(result=None):
        if a.command in _STAMP_COMMANDS:
            return None
        if a.command == 'init':
            return a.output_dir
        if a.command == 'next-round' and isinstance(result, dict) and result.get('run'):
            return Path(result['run'])
        if a.command == 'next-round':
            child_run = a.output_dir / 'run.json'
            if child_run.is_file():
                return a.output_dir
        return getattr(a, 'run', None)

    def record_learning_result(result, status_override=None):
        if a.command == 'inspect':
            return
        run_path = learning_run(result)
        if run_path is None or mode_for_run(run_path) != 'full':
            return
        from learning_workflow import record_checkpoint
        payload = result if isinstance(result, dict) else {}
        paths = _iter_paths(payload)
        status = status_override or payload.get('status') or 'COMPLETED'
        note = payload.get('next_step') or payload.get('next_action')
        try:
            record_checkpoint(run_path, a.command, status, note, paths)
        except OSError as exc:
            print(f'Learning checkpoint could not be saved: {exc}', file=sys.stderr)

    try:
        output = getattr(a, 'output', 'summary')
        if a.command == 'inspect':
            section = a.section or a.view or ('piece' if a.piece_id is not None else 'status')
            r = inspect_run(a.run, section, a.piece_id, a.filter_text, a.page, a.page_size, output, a.piece_plan, a.issues_only)
            rendered = r if output == 'full' else _summary('inspect', r, a.run)
        else:
            # Keep stdout machine-readable.  Execution evidence still lives in
            # the workflow records; only --verbose emits per-piece log events.
            with contextlib.ExitStack() as output_streams:
                log = sys.stderr if a.verbose else output_streams.enter_context(open(os.devnull, 'w'))
                # Keep the final JSON on stdout even in full mode.  Any
                # progress produced by a workflow is routed to the detailed
                # log stream (or discarded for the default compact mode).
                output_streams.enter_context(contextlib.redirect_stdout(log))
                output_streams.enter_context(contextlib.redirect_stderr(log))
                if a.command=='prepare-reference-review':
                    from artistic_reference import prepare as prepare_reference_review
                    r=prepare_reference_review(a.run,a.regions,a.output_dir,trials=a.trials)
                elif a.command=='next-round':
                    from iteration_workflow import next_round
                    r=next_round(a.run,a.assessment,a.output_dir,a.mode,a.image,a.brief,edit_annotations=a.edit_annotations)
                elif a.command=='assemble-diagnostic':
                    from iteration_workflow import assemble_diagnostic
                    r=assemble_diagnostic(a.run,a.search_report,a.output_dir,a.choices)
                elif a.command=='share-result':
                    from result_delivery import share_result
                    r=share_result(a.image,a.assessment,a.output_dir)
                elif a.command=='source-return':
                    from source_return import build_for_run
                    r=build_for_run(a.run,a.text,a.version,a.output_dir)
                elif a.command == 'prepare-stamp':
                    from stamp_generation import prepare_stamp
                    r = prepare_stamp(a.run, a.text, a.date, a.backend)
                elif a.command == 'apply-stamp':
                    from stamp_delivery import apply_stamp
                    r = apply_stamp(a.run, a.request, a.image, a.xy, a.width)
                elif a.command=='select-best':
                    from best_available import select_best
                    r=select_best(a.run,a.assessment)
                elif a.command=='start-call':
                    from case_budget import start_call
                    r=start_call(a.request,time_external_tool=getattr(a,'record_timing',False))
                elif a.command=='init':r=joint.init(a.material_manifest,a.output_dir,a.subject,a.backend,a.orientation,a.background,unavailable_backends=a.unavailable_backend,continue_case=a.continue_case,recording=a.recording)
                elif a.command=='review-geometry':
                    from album_workflow import review_geometry
                    root,run=joint.load(a.run)
                    r=review_geometry(root,run,a.assessment)
                elif a.command=='prepare':r=joint.prepare(a.run)
                elif a.command=='register-reference':r=joint.register_reference(a.run)
                elif a.command=='record-image':r=joint.record(a.run,a.image,a.attempt)
                elif a.command=='record-failure':r=joint.record_failure(a.run,a.evidence,a.attempt)
                elif a.command=='review':r=joint.review_reference(a.run,a.assessment)
                elif a.command in ('prepare-guide','record-guide','record-guide-failure','review-guide'):
                    import reference_guides
                    root,run=joint.load(a.run)
                    if a.command=='prepare-guide':r=reference_guides.prepare(root,run)
                    elif a.command=='record-guide':r=reference_guides.record(root,run,a.image,a.attempt)
                    elif a.command=='record-guide-failure':r=reference_guides.record(root,run,None,a.attempt,failure=a.evidence)
                    else:r=reference_guides.review(root,run,a.assessment)
                elif a.command=='outline-extract':r=joint.extract(a.run,a.output_dir,a.subject_mask)
                elif a.command=='geometry-fix':r=joint.fix_geometry(a.run,a.edits,a.output_dir)
                elif a.command=='reframe':r=joint.reframe(a.run,a.version,orientation=a.orientation,scale=a.scale,offset=a.offset)
                elif a.command=='outline-import':r=joint.import_plan(a.run,a.plan,a.output_dir,a.roles)
                elif a.command=='outline-revise':r=joint.revise_outline(a.run,a.parent_plan,a.revision,a.output_dir,a.prior_piece_plan,a.roles)
                elif a.command=='material-atlas':
                    from material_framing import atlas
                    r=atlas(joint.load(a.run)[0],a.output_dir)
                elif a.command=='search-materials':r=joint.search(a.run,a.piece_plan,a.output_dir,a.roles)
                elif a.command=='plan-materials':
                    from material_selection import plan_materials
                    root,_=joint.load(a.run)
                    r=plan_materials(root,a.search_report,a.output_dir,a.seconds,a.seed,a.preview_choices)
                elif a.command=='choose-materials':r=joint.choose_materials(a.run,a.search_report,a.decisions,a.output_dir)
                elif a.command=='review-trial':r=joint.review_trial(a.run,a.assessment,a.reader_id)
                elif a.command=='preflight-coverage':r=joint.preflight_coverage(a.run,a.piece_plan,a.output_dir)
                elif a.command=='add-material-sources':
                    from material_sources import extend_sources
                    r=extend_sources(a.run,a.crops,a.output_dir)
                elif a.command=='assemble':r=joint.assemble(a.run,a.piece_plan)
                elif a.command=='review-final':r=joint.finish(a.run,a.assessment)
            record_learning_result(r)
            annotate(workflow_status=r.get('status', 'COMPLETED') if isinstance(r, dict) else 'COMPLETED')
            rendered = r if output == 'full' else _summary(a.command, r, getattr(a, 'run', getattr(a, 'output_dir', Path('.'))))
        print(json.dumps(_json_value(rendered),ensure_ascii=False,indent=2));return 0
    except Exception as exc:
        from case_budget import BudgetLimitReached
        if isinstance(exc, BudgetLimitReached):
            r={'status':'SELECT_BEST_AVAILABLE','field':exc.field,
               'next_step':str(exc),'user_input_required':False}
            record_learning_result(r)
            annotate(workflow_status=r['status'])
            print(json.dumps(r,ensure_ascii=False,indent=2));return 0
        try:
            if a.command != 'inspect':
                run_path = learning_run()
                if run_path is not None and mode_for_run(run_path) == 'full':
                    from learning_workflow import record_checkpoint
                    record_checkpoint(run_path, a.command, 'FAILED', str(exc))
        except Exception:
            pass
        if isinstance(exc, (ValueError, KeyError, FileNotFoundError)):
            raise SystemExit('Collage workflow error: '+str(exc)) from exc
        raise
def main():
    initial = _PROCESS_TIMING_START if __name__ == '__main__' else sample()
    a = build_parser().parse_args()
    root = getattr(a, 'run', None)
    if a.command == 'init':
        root = a.output_dir
    elif a.command == 'start-call':
        try:
            root = root_for_request(a.request)
        except (OSError, ValueError, KeyError):
            print('Timing unavailable: image request has no associated run', file=sys.stderr)
    if a.command == 'inspect' or a.command in _STAMP_COMMANDS:
        return _execute(a)
    try:
        a.record_timing = (mode_for_init(a.recording, a.continue_case) == 'full' if a.command == 'init'
                           else root is not None and mode_for_run(root) == 'full')
    except (ValueError, OSError):
        # Let the production command report malformed initialization or run state.
        a.record_timing = False
    from workflow_metrics import collect
    metrics_root = (a.output_dir if a.command in ('init', 'next-round') else
                    root or getattr(a, 'output_dir', None))
    timing_context = (capture_run(root, 'cli.' + a.command, initial=initial)
                      if a.record_timing else contextlib.nullcontext())
    with collect(a.command, metrics_root, enabled=a.record_timing), timing_context:
        return _execute(a)


if __name__=='__main__':raise SystemExit(main())
