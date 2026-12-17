"""Stage-specific first layer, delivered only at the guide-to-geometry handoff."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1] / 'references' / 'knowledge'
THICKNESS = 'KC-thickness'
PHASES = ('定稿读图', '分区提取与锁片', '选材前定明暗', '取样、试贴与分配',
          '拼贴渲染与成品复查', '局部返修', '互动溯源交付')
HEADINGS = [f'## {n}. {phase}' for n, phase in enumerate(PHASES, 1)]
ROW = re.compile(r'- \[([^\[\]]+)\]\(entries/([\w.-]+)\.md\) (.+)')


def guide_brief(root=ROOT):
    """Read every short action and inline the mandatory rule from its source."""
    rows = [line for line in (root / 'quick-reference.md').read_text(encoding='utf-8').splitlines()
            if line.strip() and not line.startswith('# ')]
    if [line for line in rows if line.startswith('## ')] != HEADINGS:
        raise ValueError('restore the seven phases in knowledge/quick-reference.md before partitioning')
    first = ROW.fullmatch(rows[1])
    if not first or first[2] != THICKNESS:
        raise ValueError('restore the mandatory thin-structure rule before partitioning')
    entry = (root / 'entries' / (THICKNESS + '.md')).read_text(encoding='utf-8')
    fields = dict(re.findall(r'^\*\*(Applies when|Advice|Exceptions):\*\* (.+)$', entry, re.M))
    metadata = entry.split('---', 2)
    if (len(metadata) != 3 or f'candidate_id: {THICKNESS}' not in metadata[1].splitlines()
            or 'status: published' not in metadata[1].splitlines()
            or len(fields) != 3 or not all(value.strip() for value in fields.values())):
        raise ValueError('mandatory thin-structure guidance is missing or incomplete')
    # IDs locate the detailed entry without repeating the Markdown path in stdout.
    for i, line in enumerate(rows):
        if line.startswith('## '):
            continue
        match = ROW.fullmatch(line)
        if not match:
            raise ValueError('invalid row in knowledge/quick-reference.md')
        rows[i] = f'{match[1]} · {match[3]} ({match[2]})'
    rows[1:2] = [f'必读必做 · 薄结构厚度 ({THICKNESS})', fields['Applies when'],
                 fields['Advice'], fields['Exceptions']]
    return rows


def update_brief(text, entry_id, quick, conflict):
    """Replace a single active rule in place, moving it only if its phase changes."""
    if not text:
        text = '# 拼贴速查\n\n' + '\n\n'.join(HEADINGS) + '\n'
    lines = text.splitlines()
    if [line for line in lines if line.startswith('## ')] != HEADINGS:
        raise ValueError('invalid quick-reference.md phases')
    fields = [part.strip() for part in quick.split('|')]
    if (len(fields) != 3 or not re.fullmatch('[1-7]', fields[0])
            or not all(fields) or any(c in quick for c in '[]')
            or len(fields[1]) + len(fields[2]) > 60):
        raise ValueError('Quick needs phase 1–7 | short title | action and exception (60 characters combined)')
    phase, label, advice = fields
    if entry_id == THICKNESS and (phase != '1' or conflict):
        raise ValueError('keep the mandatory thin-structure rule active in phase 1')
    row = f'- [{label}](entries/{entry_id}.md) {advice}'
    heading = HEADINGS[int(phase) - 1]
    old = [i for i, line in enumerate(lines) if (match := ROW.fullmatch(line)) and match[2] == entry_id]
    for i in reversed(old):
        lines.pop(i)
    if not conflict:
        start = lines.index(heading) + 1
        end = start
        while end < len(lines) and lines[end].startswith('- '):
            end += 1
        position = old[0] if old and start <= old[0] <= end else end
        lines.insert(start if entry_id == THICKNESS else position, row)
    return '\n'.join(lines).rstrip() + '\n'
