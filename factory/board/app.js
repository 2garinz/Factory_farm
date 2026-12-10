/**
 * Factory Farm — SDD Kanban & Observability UI
 * Zero-build vanilla ES Module. Supports live SSE mode (/api/board, /api/stream, /api/artifact),
 * standalone offline snapshot export (window.__FACTORY_SNAPSHOT__), and static sample fallback.
 * When opened from the launcher hub, APIs live under /p/<slug>/.
 */

const API_BASE = (() => {
  const match = window.location.pathname.match(/^(\/p\/[^/]+)/);
  return match ? match[1] : '';
})();

const CANONICAL_COLUMNS = [
  { id: 'backlog', label: 'Backlog' },
  { id: 'spec', label: 'Spec' },
  { id: 'ready', label: 'Ready' },
  { id: 'in_progress', label: 'In Progress' },
  { id: 'review', label: 'Review' },
  { id: 'changes_requested', label: 'Changes Requested' },
  { id: 'testing', label: 'Testing' },
  { id: 'sdd_check', label: 'SDD Check' },
  { id: 'done', label: 'Done' },
  { id: 'blocked', label: 'Blocked / Needs Human' },
];

const SAMPLE_ARTIFACTS = {
  '.sdd/00-brief.md': `# Product Brief: Coffee Memory (MVP)

> Client intake normalized by Coordinator on stage 00.

## Goal
Build a fast tablet-friendly web app for a 3-location specialty coffee chain so baristas immediately look up returning guests, recall their custom drink recipes, repeat **"as usual"** orders in one tap, and let guests view their saved recipes.

## Target Users
- **Barista** (counter tablet, speed-critical, < 3 taps)
- **Store Admin** (menu options, store settings, GDPR export/delete)
- **Customer** (read-only view of personal drink recipes)

## Constraints
- Small MVP budget, run locally via \`docker-compose up\`
- TypeScript full-stack (decided at Stage 03)
- Personal data consent required (152-FZ / GDPR)`,

  '.sdd/01-spec.md': `# Spec: Coffee Memory v1.2

## 1. Context & Goals
Baristas across 3 coffee shops need sub-second recall of customer drink preferences during peak morning rushes.

## 3. Functional Requirements

### REQ-001 Customer Lookup by Phone [MUST]
Barista can search a guest by partial/full phone number or display name across all 3 chain locations.
- AC-001.1 Given a barista is on the counter screen When they type the last 4 digits of a phone number Then matching guests appear within 250ms.
- AC-001.2 Given a guest visits Store #2 after registering at Store #1 When the barista looks up their phone Then their profile and saved recipes are visible.

### REQ-002 Consent & PII Storage [MUST]
Personal data is stored only after explicit consent capture; phone numbers are masked in shared history views.
- AC-002.1 Given a new guest registration When consent checkbox is unchecked Then saving the profile is blocked with validation feedback.

### REQ-003 Custom Recipe Model & One-Tap Repeat [MUST]
Each recipe captures base drink, size, milk type, syrups, sugar, espresso shots, temperature, and barista notes; **"As Usual"** duplicates the pinned/latest order in one tap.
- AC-003.1 Given a guest has a pinned favorite recipe When the barista taps "As Usual" Then a new order log entry is recorded and toast confirmation appears.

### REQ-004 Client Read-Only Recipe View [SHOULD]
Customers can open a lightweight read-only link/view of their own saved drinks without barista privileges.
- AC-004.1 Given a customer opens their recipe token link When the page loads Then only their own drinks render and edit controls are hidden.

## 8. Changelog (Grill-me Rounds)
- **Round 1**: Confirmed phone number as primary MVP identifier (QR loyalty deferred to v2).
- **Round 2**: Clarified "As Usual" resolves to manually pinned favorite first, falling back to most recent order.`,

  '.sdd/02-questions.md': `# Grill-me: Summary (Interrogator: codex)

| ID | REQ | Severity | Question | Recommended Answer | Impact if Unresolved |
|----|-----|----------|----------|--------------------|----------------------|
| Q-001 | REQ-001 | blocker | Identify customers by phone, QR, or loyalty card? | Phone number in MVP; QR in v2 | Cannot design Customer schema |
| Q-002 | REQ-001 | blocker | Shared customer database across 3 stores or isolated? | Shared across all 3 stores | Impacts auth & tenant keys |
| Q-003 | REQ-003 | blocker | Does "As Usual" mean pinned, most frequent, or last order? | Pinned favorite first, else last order | Core UX ambiguity |
| Q-004 | REQ-002 | important | What offline behavior is expected if Wi-Fi drops? | Read-only local cache + read notice; writes require online | Sync conflict policy |

## Human Decisions (Gate G1)
- Q-001: **Approved** — Phone number lookup for MVP.
- Q-002: **Approved** — Shared DB with \`homeStoreId\` metadata.
- Q-003: **Approved** — Pinned favorite fallback to latest order.
- Q-004: **Pending clarification** for offline PII TTL (tracked in GAP-001).`,

  '.sdd/03-design.md': `# Architecture & Design: Coffee Memory

## Stack Decision (ADR-001)
- **Frontend & API**: Next.js 15 (App Router, TypeScript, Tailwind CSS)
- **ORM & DB**: Prisma ORM with SQLite (dev/demo) and PostgreSQL (production)
- **Testing**: Vitest (unit/API) + Playwright (tablet viewport e2e)

## Component Map
| Component | Path | Covers |
|---|---|---|
| Customer Directory Service | \`src/services/customers.ts\` | REQ-001, REQ-002 |
| Recipe & Repeat Engine | \`src/services/recipes.ts\` | REQ-003, REQ-005 |
| Barista Counter UI | \`src/app/counter/**\` | REQ-001, REQ-003 |
| Guest Portal | \`src/app/guest/[token]/**\` | REQ-004 |`,

  '.sdd/reviews/design-r1.md': `# Design Review Round 1 — reviewer: antigravity, author: claude

Verdict: approve

## Coverage Verification
- REQ-001: ✅ Covered via indexed \`phoneNormalized\` lookup API.
- REQ-002: ✅ Consent timestamp + revocation flag in \`Customer\` model.
- REQ-003: ✅ Dedicated \`isPinned\` flag + \`OrderHistory\` table.
- REQ-004: ✅ Signed opaque guest token avoids full customer auth in MVP.

## Notes
- [nit] Ensure phone normalization strips spaces/dashes uniformly before prefix search.`,

  '.sdd/04-tasks.yaml': `# Decomposed Tasks (Planner: antigravity)
epics:
  - id: E-01
    title: Customer Lookup & GDPR Consent
    reqs: [REQ-001, REQ-002]
  - id: E-02
    title: Barista Recipe & One-Tap Repeat
    reqs: [REQ-003, REQ-005, REQ-006]
  - id: E-03
    title: Multi-Store & Client Self-View
    reqs: [REQ-004, REQ-007, REQ-008]`,

  '.sdd/reviews/T-003-r1.md': `# Review T-003 round 1 — reviewer: antigravity, author: codex

Verdict: approve

## AC Compliance
- AC-002.1: ✅ Verified in \`tests/customers/consent.test.ts::blocks_unchecked_consent\`
- AC-002.2: ✅ Audit log entry persisted with store ID and timestamp.

## Findings
- [nit] Consider extracting phone masking helper into \`src/lib/format.ts\` for reuse in audit logs.`,

  '.sdd/reviews/T-006-r2.md': `# Review T-006 round 2 — reviewer: codex, author: claude

Verdict: changes_requested

## AC Compliance
- AC-003.1: ✅ \`tests/recipes/repeat.test.ts::repeats_pinned_recipe\` passing
- AC-003.2: ❌ Missing idempotency guard on double-tap within 800ms on tablet touchscreen

## Findings
- [blocking] Tablet double-taps create duplicate \`OrderLog\` rows. Add client debounce + server \`idempotencyKey\` window.
- [nit] Show milk alternative badge (\`Oat\`, \`Almond\`) in higher contrast on dark tablet mode.`,

  '.sdd/reviews/T-004-r1.md': `# Review T-004 round 1 — reviewer: codex, author: antigravity

Verdict: approve

## AC Compliance
- AC-001.1: ✅ Prefix lookup averaged 14ms on 2,000 seeded guests.
- AC-001.2: ✅ Cross-store lookup verified across stores 1–3.`,

  '.sdd/reports/test-report.md': `# QA Test Report (QA: antigravity)

## Summary
- **Unit & API (Vitest)**: 28 passed, 0 failed
- **E2E (Playwright @ 1024x768 tablet)**: 11 passed, 1 failed

## Failing Scenario
- \`e2e/recipe-notes.spec.ts\`: **BUG-001** — Emoji & Cyrillic syrup notes truncate when saved with trailing whitespace in \`RecipeForm\`.`,
};

const state = {
  liveBoard: null,
  board: null,
  mode: 'loading', // 'live' | 'reconnecting' | 'snapshot' | 'sample' | 'error'
  errorMessage: null,
  activeTab: 'board', // 'board' | 'pipeline' | 'timeline' | 'metrics'
  boardLayout: 'flow', // 'flow' | 'columns'
  flowPhaseId: null, // null = phase overview; else phase id for drill-down
  filters: {
    search: '',
    vendor: 'all',
    type: 'all',
    epic: 'all',
    showEpics: true,
    timelineStage: 'all',
    timelineVendor: 'all',
    timelineSearch: '',
  },
  replay: {
    active: false,
    isPlaying: false,
    stepIndex: 0,
    speed: 1,
    timerId: null,
    activeCardId: null,
    lastRenderedStep: -1,
  },
  openCardId: null,
  drawerArtifactPath: null,
  openReqId: null,
  openArtifactPath: null,
  artifactCache: new Map(),
  eventSource: null,
};

/* ---------- Utilities & Escaping ---------- */

function cssEscape(value) {
  if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
    return CSS.escape(String(value));
  }
  return String(value).replace(/["\\]/g, '\\$&');
}

function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function normalizeVendor(raw) {
  const val = String(raw || '').trim().toLowerCase();
  if (!val) {
    return { key: 'unknown', label: 'Unassigned', short: '—', colorClass: 'vendor-neutral' };
  }
  if (val.includes('claude') || val.includes('anthropic')) {
    return { key: 'claude', label: 'Claude', short: 'Claude', colorClass: 'vendor-claude' };
  }
  if (val.includes('codex') || val.includes('gpt') || val.includes('openai')) {
    return { key: 'codex', label: 'Codex / GPT', short: 'Codex', colorClass: 'vendor-codex' };
  }
  if (val.includes('antigravity') || val.includes('gemini') || val.includes('google')) {
    return { key: 'antigravity', label: 'Gemini', short: 'Gemini', colorClass: 'vendor-antigravity' };
  }
  if (val.includes('cursor')) {
    return { key: 'cursor', label: 'Cursor', short: 'Cursor', colorClass: 'vendor-cursor' };
  }
  if (val.includes('human') || val.includes('owner')) {
    return { key: 'human', label: 'Human', short: 'Human', colorClass: 'vendor-human' };
  }
  return { key: val, label: raw, short: raw, colorClass: 'vendor-neutral' };
}

function formatDuration(sec) {
  const num = Number(sec);
  if (!Number.isFinite(num) || num <= 0) return '0s';
  const total = Math.floor(num);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function formatRelativeTime(isoStr, referenceIso) {
  if (!isoStr) return '—';
  const target = Date.parse(isoStr);
  if (!Number.isFinite(target)) return String(isoStr);
  const ref = referenceIso && Number.isFinite(Date.parse(referenceIso))
    ? Date.parse(referenceIso)
    : Date.now();
  const diffSec = Math.max(0, Math.floor((ref - target) / 1000));
  if (diffSec < 60) return `${diffSec}s`;
  const min = Math.floor(diffSec / 60);
  if (min < 60) return `${min}m`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ${min % 60}m`;
  const days = Math.floor(hr / 24);
  return `${days}d ${hr % 24}h`;
}

function formatTimestamp(isoStr) {
  if (!isoStr) return '—';
  const ms = Date.parse(isoStr);
  if (!Number.isFinite(ms)) return escapeHtml(isoStr);
  const d = new Date(ms);
  const hh = String(d.getUTCHours()).padStart(2, '0');
  const mm = String(d.getUTCMinutes()).padStart(2, '0');
  const ss = String(d.getUTCSeconds()).padStart(2, '0');
  const mon = String(d.getUTCMonth() + 1).padStart(2, '0');
  const day = String(d.getUTCDate()).padStart(2, '0');
  return `${d.getUTCFullYear()}-${mon}-${day} ${hh}:${mm}:${ss}Z`;
}

function formatStatusLabel(status) {
  return String(status || 'pending').replace(/_/g, ' ');
}

function statusClass(status) {
  const s = String(status || 'pending').toLowerCase().replace(/[^a-z0-9_]/g, '_');
  return `is-${s}`;
}

/* ---------- Safe Markdown Renderer ---------- */

function sanitizeUrl(rawUrl) {
  const trimmed = String(rawUrl || '').trim();
  if (/^(https?:\/\/|\/|#)/i.test(trimmed)) {
    return escapeHtml(trimmed);
  }
  return null;
}

function formatBadgeTokens(escapedHtml) {
  return escapedHtml
    .replace(/\[(MUST|SHOULD|COULD|WONT)\]/g, (_, p) => {
      const cls = p === 'MUST' ? 'md-badge-bad' : p === 'SHOULD' ? 'md-badge-warn' : 'md-badge-info';
      return `<span class="md-badge ${cls}">[${p}]</span>`;
    })
    .replace(/\[(blocking)\]/gi, '<span class="md-badge md-badge-bad">[blocking]</span>')
    .replace(/\[(nit)\]/gi, '<span class="md-badge md-badge-info">[nit]</span>')
    .replace(/\b(changes_requested|failed|gaps_found)\b/g, '<span class="md-badge md-badge-bad">$1</span>')
    .replace(/\b(approve|approved|passed|compliant)\b/g, '<span class="md-badge md-badge-good">$1</span>')
    .replace(/(✅)/g, '<span class="md-badge md-badge-good">✅</span>')
    .replace(/(❌)/g, '<span class="md-badge md-badge-bad">❌</span>')
    .replace(/\b(REQ-\d+)\b/g, '<button type="button" class="req-inline-link" data-req-id="$1">$1</button>');
}

function renderInlinePlainSegment(rawSegment) {
  let out = escapeHtml(rawSegment);
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  out = out.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
  return formatBadgeTokens(out);
}

function renderInlineMarkdown(rawText) {
  const str = String(rawText || '');
  // Split inline code spans first so code text stays literal and never gets bold/link/badge formatted
  const parts = str.split(/(`[^`]+`)/g);
  return parts.map((part) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return `<code>${escapeHtml(part.slice(1, -1))}</code>`;
    }
    // Split markdown links next so URLs/hrefs are never altered by bold/italic/REQ-token transforms
    const segments = part.split(/(\[[^\]]+\]\([^)]+\))/g);
    return segments.map((seg) => {
      const linkMatch = seg.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch) {
        const safeHref = sanitizeUrl(linkMatch[2]);
        const safeLabel = escapeHtml(linkMatch[1]);
        return safeHref
          ? `<a href="${safeHref}" target="_blank" rel="noopener noreferrer">${safeLabel}</a>`
          : safeLabel;
      }
      return renderInlinePlainSegment(seg);
    }).join('');
  }).join('');
}

function isTableSeparator(line) {
  return /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/.test(line);
}

function splitTableRow(line) {
  let trimmed = line.trim();
  if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
  if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
  return trimmed.split('|').map((cell) => cell.trim());
}

function renderMarkdown(markdown) {
  const text = String(markdown || '').replace(/\r\n?/g, '\n');
  const lines = text.split('\n');
  const html = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code blocks
    const fenceMatch = line.match(/^```([a-zA-Z0-9_+-]*)\s*$/);
    if (fenceMatch) {
      const lang = fenceMatch[1] || 'text';
      i += 1;
      const codeLines = [];
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      html.push(
        `<div class="md-codeblock">` +
        `<div class="md-code-lang">${escapeHtml(lang)}</div>` +
        `<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>` +
        `</div>`,
      );
      continue;
    }

    // Blank line
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^\s*(---|___|\*\*\*)\s*$/.test(line)) {
      html.push('<hr>');
      i += 1;
      continue;
    }

    // Headings
    const headingMatch = line.match(/^(#{1,4})\s+(.*)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      html.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`);
      i += 1;
      continue;
    }

    // Tables
    if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      const headHtml = headers.map((h) => `<th>${renderInlineMarkdown(h)}</th>`).join('');
      const bodyHtml = rows.map((row) => {
        const cells = headers.map((_, idx) => `<td>${renderInlineMarkdown(row[idx] ?? '')}</td>`).join('');
        return `<tr>${cells}</tr>`;
      }).join('');
      html.push(
        `<div class="md-table-wrap"><table><thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table></div>`,
      );
      continue;
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const quoteLines = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      html.push(`<blockquote>${quoteLines.map((l) => renderInlineMarkdown(l)).join('<br>')}</blockquote>`);
      continue;
    }

    // Unordered list
    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        let itemText = lines[i].replace(/^\s*[-*]\s+/, '');
        const checkMatch = itemText.match(/^\[([ xX])\]\s+(.*)$/);
        if (checkMatch) {
          const checked = checkMatch[1].toLowerCase() === 'x';
          itemText = `${checked ? '✅' : '☐'} ${checkMatch[2]}`;
        }
        items.push(`<li>${renderInlineMarkdown(itemText)}</li>`);
        i += 1;
      }
      html.push(`<ul>${items.join('')}</ul>`);
      continue;
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        const itemText = lines[i].replace(/^\s*\d+\.\s+/, '');
        items.push(`<li>${renderInlineMarkdown(itemText)}</li>`);
        i += 1;
      }
      html.push(`<ol>${items.join('')}</ol>`);
      continue;
    }

    // Paragraph (consume consecutive non-block lines)
    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^```/.test(lines[i]) &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*(---|___|\*\*\*)\s*$/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i]) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    html.push(`<p>${renderInlineMarkdown(paraLines.join(' '))}</p>`);
  }

  return html.join('\n');
}

/* ---------- Snapshot / Live Data Loading ---------- */

function normalizeArtifactKey(relpath) {
  return String(relpath || '')
    .replace(/^\.\//, '')
    .replace(/^\/+/, '')
    .replace(/^\.sdd\//, '');
}

function lookupSnapshotArtifact(relpath) {
  const snap = window.__FACTORY_SNAPSHOT__;
  if (!snap || !snap.artifacts) return null;
  if (Object.prototype.hasOwnProperty.call(snap.artifacts, relpath)) {
    return snap.artifacts[relpath];
  }
  const rawNorm = String(relpath).replace(/^\.\//, '').replace(/^\/+/, '');
  const sddNorm = normalizeArtifactKey(relpath);
  for (const [k, v] of Object.entries(snap.artifacts)) {
    const kRaw = k.replace(/^\.\//, '').replace(/^\/+/, '');
    if (kRaw === rawNorm || normalizeArtifactKey(k) === sddNorm) {
      return v;
    }
  }
  return null;
}

async function fetchArtifactContent(relpath, forceRefresh = false) {
  if (!relpath) return { content: '', error: 'No artifact path specified.' };
  if (!forceRefresh && state.artifactCache.has(relpath)) {
    return state.artifactCache.get(relpath);
  }

  if (window.__FACTORY_SNAPSHOT__) {
    const content = lookupSnapshotArtifact(relpath);
    const result = content !== null
      ? { content: String(content), error: null }
      : { content: null, error: `Artifact "${relpath}" was not bundled in this snapshot.` };
    state.artifactCache.set(relpath, result);
    return result;
  }

  try {
    const res = await fetch(`${API_BASE}/api/artifact?path=${encodeURIComponent(relpath)}`, { cache: 'no-store' });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    const result = { content: String(data?.content ?? ''), error: null };
    state.artifactCache.set(relpath, result);
    return result;
  } catch (err) {
    if (state.mode === 'sample') {
      const normalized = String(relpath).replace(/^\.\//, '');
      const withSdd = normalized.startsWith('.sdd/') ? normalized : `.sdd/${normalized}`;
      const sampleContent = SAMPLE_ARTIFACTS[relpath] ?? SAMPLE_ARTIFACTS[normalized] ?? SAMPLE_ARTIFACTS[withSdd];
      if (sampleContent !== undefined) {
        const result = { content: sampleContent, error: null };
        state.artifactCache.set(relpath, result);
        return result;
      }
      return {
        content: null,
        error: `Sample artifact preview not included for "${relpath}". Run \`factory board serve\` to inspect live project files.`,
      };
    }
    return {
      content: null,
      error: `Could not load "${relpath}" (${err?.message || 'network error'}).`,
    };
  }
}

function connectEventStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (typeof EventSource === 'undefined' || state.mode !== 'live') return;

  try {
    const es = new EventSource(`${API_BASE}/api/stream`);
    state.eventSource = es;

    es.onopen = () => {
      if (state.mode === 'reconnecting') {
        state.mode = 'live';
        renderConnectionStatus();
      }
    };

    es.addEventListener('board', (ev) => {
      try {
        const nextBoard = JSON.parse(ev.data);
        if (nextBoard && typeof nextBoard === 'object') {
          state.mode = 'live';
          state.errorMessage = null;
          // Clear cached non-snapshot artifacts on live updates so open previews reflect edits
          state.artifactCache.clear();
          applyBoardData(nextBoard);
        }
      } catch (parseErr) {
        console.warn('Failed to parse SSE board payload:', parseErr);
      }
    });

    es.onerror = () => {
      if (state.mode === 'live') {
        state.mode = 'reconnecting';
        renderConnectionStatus();
      }
    };
  } catch (err) {
    console.warn('SSE unavailable:', err);
  }
}

async function loadInitialBoard(isManualRefresh = false) {
  const refreshBtn = document.getElementById('btn-refresh');
  if (refreshBtn && isManualRefresh) refreshBtn.classList.add('is-spinning');

  try {
    if (window.__FACTORY_SNAPSHOT__ && window.__FACTORY_SNAPSHOT__.board) {
      state.mode = 'snapshot';
      state.errorMessage = null;
      applyBoardData(window.__FACTORY_SNAPSHOT__.board);
      return;
    }

    // Try live backend API first
    try {
      const apiRes = await fetch(`${API_BASE}/api/board`, { cache: 'no-store' });
      if (!apiRes.ok) throw new Error(`HTTP ${apiRes.status}`);
      const boardJson = await apiRes.json();
      if (!boardJson || typeof boardJson !== 'object' || !Array.isArray(boardJson.cards)) {
        throw new Error(`Invalid ${API_BASE || ''}/api/board payload`);
      }
      state.mode = 'live';
      state.errorMessage = null;
      state.artifactCache.clear();
      applyBoardData(boardJson);
      if (!state.eventSource || isManualRefresh) {
        connectEventStream();
      }
      return;
    } catch (_apiErr) {
      // Fall back cleanly to sample-board.json when served statically
    }

    const sampleRes = await fetch('./sample-board.json', { cache: 'no-store' });
    if (!sampleRes.ok) {
      throw new Error(`HTTP ${sampleRes.status} loading ./sample-board.json`);
    }
    const sampleJson = await sampleRes.json();
    state.mode = 'sample';
    state.errorMessage = null;
    applyBoardData(sampleJson);
  } catch (err) {
    state.mode = 'error';
    state.errorMessage =
      `Unable to load /api/board or ./sample-board.json (${err?.message || 'error'}). ` +
      `If opened directly via file://, run "factory board serve" or open an exported snapshot HTML.`;
    renderConnectionStatus();
    renderGlobalBanner();
  } finally {
    if (refreshBtn) {
      setTimeout(() => refreshBtn.classList.remove('is-spinning'), 250);
    }
  }
}

/* ---------- Replay State Reconstruction Engine ---------- */

const VALID_COLUMN_SET = new Set(CANONICAL_COLUMNS.map((c) => c.id));

function normalizeStageKey(raw) {
  return String(raw || '')
    .trim()
    .toLowerCase()
    .replace(/^\d+[a-z]?[-_]/, '')
    .replace(/-/g, '_');
}

function findReplayStage(stages, stageRef) {
  if (!stageRef) return null;
  const exact = stages.find(
    (s) => s.id === stageRef || String(s.index) === String(stageRef) || String(s.number) === String(stageRef),
  );
  if (exact) return exact;
  const norm = normalizeStageKey(stageRef);
  return stages.find((s) => normalizeStageKey(s.id) === norm) || null;
}

function inferCardTypeFromId(cardId) {
  const upper = String(cardId || '').toUpperCase();
  if (upper.startsWith('E-')) return 'epic';
  if (upper.startsWith('BUG-')) return 'bug';
  if (upper.startsWith('GAP-')) return 'gap';
  if (upper.startsWith('SC-')) return 'spec-change';
  return 'task';
}

function parseColumnFromEvent(ev, stageKey, cardType) {
  const action = String(ev.action || '').toLowerCase();
  const msg = String(ev.message || '');

  const explicitCol = msg.match(/\bcolumn\s*=\s*([a-z_]+)/i);
  if (explicitCol && VALID_COLUMN_SET.has(explicitCol[1].toLowerCase())) {
    return explicitCol[1].toLowerCase();
  }

  const arrowCol = msg.match(/(?:->|moved\s+to|column\s+to)\s*([a-z_]+)/i);
  if (arrowCol && VALID_COLUMN_SET.has(arrowCol[1].toLowerCase())) {
    return arrowCol[1].toLowerCase();
  }

  if (action === 'bug_opened') return 'in_progress';
  if (action === 'spec_change_drafted') return 'spec';
  if (action === 'escalated_to_human') return 'blocked';
  if (action === 'sdd_check_started') return 'sdd_check';
  if (['task_started', 'worktree_created', 'worker_dispatched'].includes(action)) return 'in_progress';
  if (action === 'changes_requested' || /\bchanges_requested\b/i.test(msg)) return 'changes_requested';
  if (['review_requested', 'review_started'].includes(action)) return 'review';
  if (action === 'reviewer_assigned') return 'review';
  if (['approve', 'approved', 'task_merged', 'code_review_completed'].includes(action)) return 'done';
  if (action === 'review_approved') {
    if (stageKey === 'design_review' || cardType === 'epic') return null;
    return 'done';
  }
  if (action === 'card_moved' || action === 'card_updated') {
    for (const col of CANONICAL_COLUMNS) {
      const idPat = new RegExp(`\\b${col.id.replace('_', '[_\\s]')}\\b`, 'i');
      const labelPat = new RegExp(`\\b${col.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i');
      if (idPat.test(msg) || labelPat.test(msg)) {
        return col.id;
      }
    }
  }
  return null;
}

function setCardSubtasksForColumn(card, column) {
  const subtasks = Array.isArray(card.subtasks) ? card.subtasks : [];
  if (!subtasks.length) return;

  if (['backlog', 'spec', 'ready'].includes(column)) {
    for (const st of subtasks) st.status = 'pending';
  } else if (column === 'in_progress') {
    const hasProgress = subtasks.some((st) => st.status === 'done' || st.status === 'in_progress');
    if (!hasProgress) {
      subtasks[0].status = 'in_progress';
    }
  } else if (column === 'changes_requested') {
    const lastIdx = subtasks.length - 1;
    subtasks.forEach((st, idx) => {
      st.status = idx < lastIdx ? 'done' : 'in_progress';
    });
  } else if (['review', 'testing', 'sdd_check', 'done'].includes(column)) {
    for (const st of subtasks) st.status = 'done';
  }
}

function parseReviewRoundHint(ev) {
  const msg = String(ev.message || '');
  const art = String(ev.artifact || '');
  const msgMatch = msg.match(/\bround\s+(\d+)\b/i);
  if (msgMatch) return Number(msgMatch[1]);
  const artMatch = art.match(/-r(\d+)\b/i);
  if (artMatch) return Number(artMatch[1]);
  return null;
}

const KNOWN_VENDOR_MENTIONS = new Set([
  'claude', 'codex', 'antigravity', 'cursor', 'gemini', 'gpt', 'anthropic', 'openai', 'google',
]);

function parseVendorMention(text, kind) {
  const re = kind === 'author'
    ? /\bauthor\s*(?:[=:]\s*['"]?|\s+['"]?)([a-z0-9_-]+)/i
    : /\breviewer\s*(?:[=:]\s*['"]?|\s+['"]?)([a-z0-9_-]+)/i;
  const m = String(text || '').match(re);
  if (!m) return null;
  const candidate = m[1].toLowerCase();
  return KNOWN_VENDOR_MENTIONS.has(candidate) ? normalizeVendor(candidate).key : null;
}

function computeSecDiff(startIso, endIso) {
  const a = Date.parse(startIso || '');
  const b = Date.parse(endIso || '');
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return Math.max(0, Math.round((b - a) / 1000));
}

function syncDynamicEpicColumns(virtualCards) {
  for (const card of virtualCards.values()) {
    if (card.type !== 'epic' || card.column === 'done') continue;
    const childIds = Array.isArray(card.children) ? card.children : [];
    const childCols = childIds
      .map((cid) => virtualCards.get(cid)?.column)
      .filter(Boolean);
    if (!childCols.length) continue;

    if (childCols.some((c) => c === 'in_progress' || c === 'review' || c === 'changes_requested')) {
      card.column = 'in_progress';
      card.orca_status = 'in_progress';
    } else if (childCols.some((c) => c === 'testing' || c === 'sdd_check')) {
      card.column = 'testing';
      card.orca_status = 'in_progress';
    } else if (childCols.some((c) => c === 'ready') && card.column === 'backlog') {
      card.column = 'ready';
      card.orca_status = 'ready';
    }
  }
}

function unlockDependentBacklogCards(virtualCards) {
  for (const card of virtualCards.values()) {
    if (card.column !== 'backlog' || card.type === 'epic') continue;
    const deps = Array.isArray(card.deps) ? card.deps : [];
    if (deps.length > 0 && deps.every((depId) => virtualCards.get(depId)?.column === 'done')) {
      card.column = 'ready';
      card.orca_status = 'ready';
    }
  }
}

function buildBoardAtReplayStep(liveBoard, stepIndex) {
  if (!liveBoard || typeof liveBoard !== 'object') return null;

  const allEvents = Array.isArray(liveBoard.events) ? liveBoard.events : [];
  const step = Math.max(0, Math.min(Number.isFinite(stepIndex) ? Math.floor(stepIndex) : 0, allEvents.length));
  const sliceEvents = allEvents.slice(0, step);

  const liveStages = Array.isArray(liveBoard.stages) ? liveBoard.stages : [];
  const liveStagesByNorm = new Map(liveStages.map((s) => [normalizeStageKey(s.id), s]));
  const stages = liveStages.map((st) => ({
    ...st,
    status: 'pending',
    started_at: null,
    completed_at: null,
    duration_sec: 0,
    artifact: null,
    loops: 0,
  }));

  const gates = (Array.isArray(liveBoard.gates) ? liveBoard.gates : []).map((g) => ({
    ...g,
    status: 'pending',
    decided_at: null,
    note: null,
  }));

  const liveCards = Array.isArray(liveBoard.cards) ? liveBoard.cards : [];
  const liveCardsById = new Map(liveCards.map((c) => [c.id, c]));
  const virtualCards = new Map();

  const liveReqs = liveBoard.reqs && typeof liveBoard.reqs === 'object' ? liveBoard.reqs : {};
  const reqs = {};
  for (const [reqId, r] of Object.entries(liveReqs)) {
    reqs[reqId] = {
      ...r,
      acs: Array.isArray(r.acs) ? r.acs.map((ac) => (typeof ac === 'object' ? { ...ac } : ac)) : [],
      covered_by_tasks: Array.isArray(r.covered_by_tasks) ? [...r.covered_by_tasks] : [],
      covered_by_tests: Array.isArray(r.covered_by_tests) ? [...r.covered_by_tests] : [],
      status: 'missing',
    };
  }

  function ensureReplayCard(cardId, defaultCol = 'spec', ts = null) {
    if (!cardId) return null;
    if (virtualCards.has(cardId)) return virtualCards.get(cardId);
    const bp = liveCardsById.get(cardId);
    const card = bp
      ? {
          ...bp,
          column: defaultCol,
          subtasks: (Array.isArray(bp.subtasks) ? bp.subtasks : []).map((s) => ({ ...s, status: 'pending' })),
          artifacts: [],
          agent: null,
          author_vendor: null,
          reviewer_vendor: null,
          review_round: 0,
          verdict: null,
          started_at: null,
          updated_at: ts || bp.updated_at || null,
          orca_status: defaultCol === 'ready' ? 'ready' : 'pending',
          children: Array.isArray(bp.children) ? [...bp.children] : [],
          reqs: Array.isArray(bp.reqs) ? [...bp.reqs] : [],
          acs: Array.isArray(bp.acs) ? [...bp.acs] : [],
          deps: Array.isArray(bp.deps) ? [...bp.deps] : [],
          owns: Array.isArray(bp.owns) ? [...bp.owns] : [],
          dod: Array.isArray(bp.dod) ? [...bp.dod] : [],
        }
      : {
          id: cardId,
          type: inferCardTypeFromId(cardId),
          title: cardId,
          parent: null,
          children: [],
          subtasks: [],
          reqs: [],
          acs: [],
          size: null,
          deps: [],
          owns: [],
          dod: [],
          column: defaultCol,
          agent: null,
          author_vendor: null,
          reviewer_vendor: null,
          review_round: 0,
          verdict: null,
          started_at: null,
          updated_at: ts || null,
          artifacts: [],
          orca_task_id: null,
          orca_status: defaultCol === 'ready' ? 'ready' : 'pending',
        };
    virtualCards.set(cardId, card);
    return card;
  }

  let currentStage = stages[0]?.id || liveBoard.current_stage || 'intake';
  let prevStage = null;
  let changesRequestedEvents = 0;
  let decomposed = false;
  let qaPassed = false;
  let auditPassed = false;
  const vendorActivity = { claude: 0, codex: 0, antigravity: 0, cursor: 0 };

  for (const ev of sliceEvents) {
    const action = String(ev.action || '').toLowerCase();
    const msg = String(ev.message || '');
    const stageKey = normalizeStageKey(ev.stage);
    const st = findReplayStage(stages, ev.stage);

    const vNorm = normalizeVendor(ev.vendor).key;
    if (Object.prototype.hasOwnProperty.call(vendorActivity, vNorm)) {
      vendorActivity[vNorm] += 1;
    }

    // 1. Update stage state machine
    if (st) {
      currentStage = st.id;
      if (ev.artifact && (!ev.card_id || ['stage_completed', 'stage_done', 'dag_created', 'plan_synced_to_orca', 'design_approved', 'code_review_completed', 'qa_passed', 'audit_passed', 'report_published', 'grill_round', 'grill_me_round_1'].includes(action))) {
        st.artifact = ev.artifact;
      }

      if (action === 'stage_started') {
        st.status = 'in_progress';
        if (!st.started_at) st.started_at = ev.ts || null;
        st.completed_at = null;
      } else if (action === 'stage_loopback') {
        if (prevStage && prevStage.id !== st.id) {
          prevStage.loops = (prevStage.loops || 0) + 1;
          const lo = Math.min(st.index ?? 0, prevStage.index ?? 0);
          const hi = Math.max(st.index ?? 0, prevStage.index ?? 0);
          for (const other of stages) {
            const idx = other.index ?? 0;
            if (idx > lo && idx <= hi) {
              other.status = 'pending';
              other.completed_at = null;
            }
          }
        } else {
          st.loops = (st.loops || 0) + 1;
        }
        st.status = 'in_progress';
        st.started_at = ev.ts || st.started_at;
        st.completed_at = null;
      } else if (['stage_completed', 'stage_done', 'dag_created', 'plan_synced_to_orca', 'design_approved', 'code_review_completed', 'qa_passed', 'audit_passed', 'report_published'].includes(action)) {
        st.status = 'done';
        if (!st.started_at) st.started_at = ev.ts || null;
        st.completed_at = ev.ts || st.completed_at;
        const diff = computeSecDiff(st.started_at, st.completed_at);
        const liveDur = Number(liveStagesByNorm.get(normalizeStageKey(st.id))?.duration_sec || 0);
        st.duration_sec = diff && diff > 0 ? diff : (st.duration_sec || liveDur);
      } else if (['gate_approved', 'review_approved'].includes(action) && (!ev.card_id || inferCardTypeFromId(ev.card_id) === 'epic')) {
        st.status = 'done';
        if (!st.started_at) st.started_at = ev.ts || null;
        st.completed_at = ev.ts || st.completed_at;
        const liveDur = Number(liveStagesByNorm.get(normalizeStageKey(st.id))?.duration_sec || 0);
        st.duration_sec = computeSecDiff(st.started_at, st.completed_at) || st.duration_sec || liveDur;
        if (stageKey === 'design_review') {
          const designSt = findReplayStage(stages, 'design');
          if (designSt && designSt.status === 'pending') {
            designSt.status = 'done';
            designSt.artifact = designSt.artifact || liveStagesByNorm.get('design')?.artifact || null;
            designSt.duration_sec = Number(liveStagesByNorm.get('design')?.duration_sec || 0);
          }
        }
      } else if (st.status === 'pending') {
        st.status = 'in_progress';
        if (!st.started_at) st.started_at = ev.ts || null;
      }
      prevStage = st;
    }

    if (action === 'qa_passed') qaPassed = true;
    if (action === 'audit_passed') auditPassed = true;

    // 2. Update gates
    if (['gate_created', 'gate_approved', 'gate_rejected', 'design_approved'].includes(action) || (action === 'review_approved' && stageKey === 'design_review')) {
      const explicitGate = msg.match(/\b(G[123])\b/i);
      const targetGate = explicitGate
        ? gates.find((g) => g.id === explicitGate[1].toUpperCase())
        : gates.find((g) => normalizeStageKey(g.stage) === stageKey);
      if (targetGate) {
        if (action === 'gate_created') {
          targetGate.status = 'pending';
          targetGate.note = ev.message || targetGate.note;
        } else if (action === 'gate_rejected') {
          targetGate.status = 'rejected';
          targetGate.decided_at = ev.ts || targetGate.decided_at;
          targetGate.note = ev.message || targetGate.note;
        } else {
          targetGate.status = 'approved';
          targetGate.decided_at = ev.ts || targetGate.decided_at;
          targetGate.note = ev.message || targetGate.note;
        }
      }
    }

    // 3. Decompose / plan sync reveals planned epics and tasks in ready/backlog
    if (action === 'plan_synced_to_orca' || action === 'dag_created') {
      decomposed = true;
      for (const bp of liveCards) {
        if (bp.type && !['epic', 'task'].includes(bp.type)) continue;
        const deps = Array.isArray(bp.deps) ? bp.deps : [];
        const initCol = deps.length > 0 ? 'backlog' : 'ready';
        if (virtualCards.has(bp.id)) {
          const existing = virtualCards.get(bp.id);
          if (existing.column === 'spec') {
            existing.column = initCol;
            existing.orca_status = initCol === 'ready' ? 'ready' : 'pending';
          }
        } else {
          ensureReplayCard(bp.id, initCol, ev.ts);
        }
      }
      for (const r of Object.values(reqs)) {
        if (r.status === 'missing' && r.covered_by_tasks.length > 0) {
          r.status = 'linked';
        }
      }
    }

    // 4. Card creation, transitions, and review rounds
    const cardIdsToTouch = [];
    if (ev.card_id) cardIdsToTouch.push(ev.card_id);
    if (action === 'task_started') {
      const extraMatches = msg.match(/\bT-\d+\b/g) || [];
      for (const tid of extraMatches) {
        if (!cardIdsToTouch.includes(tid)) cardIdsToTouch.push(tid);
      }
    }

    if (action === 'changes_requested' || /\bverdict\s*=\s*changes_requested\b/i.test(msg)) {
      changesRequestedEvents += 1;
    }

    for (const cid of cardIdsToTouch) {
      const bp = liveCardsById.get(cid);
      const cardType = bp?.type || inferCardTypeFromId(cid);
      const fallbackCol = decomposed ? 'ready' : 'spec';
      const card = ensureReplayCard(cid, fallbackCol, ev.ts);
      if (!card) continue;

      card.updated_at = ev.ts || card.updated_at;
      if (ev.artifact && !card.artifacts.includes(ev.artifact)) {
        card.artifacts.push(ev.artifact);
      }

      const parsedAuthor = parseVendorMention(msg, 'author');
      const parsedReviewer = parseVendorMention(msg, 'reviewer');
      if (parsedAuthor) card.author_vendor = parsedAuthor;
      if (parsedReviewer) card.reviewer_vendor = parsedReviewer;

      if (ev.vendor && normalizeVendor(ev.vendor).key !== 'human') {
        card.agent = {
          role: ev.role || card.agent?.role || 'developer',
          vendor: ev.vendor,
          dispatch: bp?.agent?.dispatch || card.agent?.dispatch || null,
        };
        if ((ev.role === 'developer' || !ev.role) && !card.author_vendor && action !== 'reviewer_assigned') {
          card.author_vendor = ev.vendor;
        }
        if (ev.role === 'reviewer' && !card.reviewer_vendor) {
          card.reviewer_vendor = ev.vendor;
        }
      }

      const targetCol = parseColumnFromEvent(ev, stageKey, cardType);
      const verdictMatch = msg.match(/\bverdict\s*=\s*([a-z_]+)/i);
      if (verdictMatch) {
        card.verdict = verdictMatch[1].toLowerCase();
      }

      const roundHint = parseReviewRoundHint(ev);
      if (action === 'changes_requested' || targetCol === 'changes_requested') {
        card.verdict = 'changes_requested';
        card.review_round = roundHint ?? Math.max(1, card.review_round || 0);
      } else if (targetCol === 'review' && card.column === 'changes_requested') {
        card.review_round = roundHint ?? (card.review_round || 1) + 1;
        card.verdict = 'pending';
      } else if ((action === 'reviewer_assigned' || targetCol === 'review') && card.review_round === 0) {
        card.review_round = roundHint ?? 1;
      } else if (['review_approved', 'approve', 'approved', 'task_merged'].includes(action) || (targetCol === 'done' && card.type === 'task')) {
        card.verdict = card.verdict || 'approve';
        if (card.review_round === 0 && (card.reviewer_vendor || roundHint)) {
          card.review_round = roundHint ?? 1;
        }
      }
      if (roundHint && roundHint > card.review_round) {
        card.review_round = roundHint;
      }

      if (targetCol) {
        card.column = targetCol;
        if (targetCol === 'in_progress') {
          if (!card.started_at) card.started_at = ev.ts || null;
          if (!card.author_vendor && bp?.author_vendor) card.author_vendor = bp.author_vendor;
        }
        card.orca_status = targetCol === 'done'
          ? 'completed'
          : targetCol === 'blocked'
            ? 'blocked'
            : targetCol === 'ready'
              ? 'ready'
              : targetCol === 'backlog'
                ? 'pending'
                : 'running';
        setCardSubtasksForColumn(card, targetCol);
      }

      if (card.type === 'bug' || action === 'bug_opened') {
        for (const reqId of card.reqs) {
          if (reqs[reqId] && liveReqs[reqId]?.status === 'failed') {
            reqs[reqId].status = 'failed';
          }
        }
      }
    }

    unlockDependentBacklogCards(virtualCards);
    syncDynamicEpicColumns(virtualCards);
  }

  // Update in-progress stage elapsed durations up to current replay timestamp
  const currentTs = sliceEvents.length > 0 ? sliceEvents[sliceEvents.length - 1].ts : null;
  for (const st of stages) {
    if (st.status === 'in_progress' && st.started_at && currentTs) {
      const elapsed = computeSecDiff(st.started_at, currentTs);
      if (elapsed !== null) st.duration_sec = elapsed;
    }
  }

  // Recompute progressive REQ statuses
  const hasFullPipelineEvents = allEvents.some((e) => ['qa_passed', 'audit_passed'].includes(String(e.action || '').toLowerCase()));
  for (const [reqId, r] of Object.entries(reqs)) {
    const liveStatus = liveReqs[reqId]?.status;
    if (r.status === 'failed') continue;
    if (liveStatus === 'passed') {
      const covTasks = r.covered_by_tasks.filter((tid) => liveCardsById.has(tid));
      const allDone = covTasks.length > 0 && covTasks.every((tid) => virtualCards.get(tid)?.column === 'done');
      const anyProgressed = covTasks.some((tid) => ['done', 'sdd_check'].includes(virtualCards.get(tid)?.column));
      if (qaPassed || auditPassed || allDone || (!hasFullPipelineEvents && anyProgressed)) {
        r.status = 'passed';
      }
    }
  }

  const cardsList = Array.from(virtualCards.values());
  const activeWorkers = cardsList
    .filter((c) => ['in_progress', 'review', 'testing', 'sdd_check'].includes(c.column) && c.agent?.vendor)
    .map((c) => ({
      dispatchId: c.agent.dispatch || `disp_${c.id}`,
      taskId: c.id,
      role: c.agent.role || 'developer',
      agent: c.agent.vendor,
      terminalState: 'running',
      worktree: `.orca/worktrees/task-${c.id}`,
    }));

  // Compute progressive metrics
  let totalSubtasks = 0;
  let doneSubtasks = 0;
  let reviewRoundsTotal = 0;
  let bugsFound = 0;
  let gapsFound = 0;
  const crossReviews = [];

  for (const c of cardsList) {
    const subs = Array.isArray(c.subtasks) ? c.subtasks : [];
    totalSubtasks += subs.length;
    doneSubtasks += subs.filter((s) => s.status === 'done').length;
    reviewRoundsTotal += Number(c.review_round || 0);
    if (c.type === 'bug') bugsFound += 1;
    if (c.type === 'gap') gapsFound += 1;
    if (c.reviewer_vendor || c.review_round > 0 || c.verdict) {
      crossReviews.push({
        task_id: c.id,
        title: c.title || c.id,
        author: c.author_vendor,
        reviewer: c.reviewer_vendor,
        rounds: c.review_round || 0,
        verdict: c.verdict || 'pending',
      });
    }
  }

  const reqValues = Object.values(reqs);
  const mustReqs = reqValues.filter((r) => r.priority === 'MUST');
  const liveMetrics = liveBoard.metrics || {};
  const estCost = step >= allEvents.length ? liveMetrics.estimated_cost_usd ?? null : null;
  const totalDur = Math.round(stages.reduce((acc, s) => acc + Number(s.duration_sec || 0), 0));
  const changesRequestedCards = cardsList.filter(
    (c) => c.column === 'changes_requested' || c.verdict === 'changes_requested',
  ).length;

  return {
    project: liveBoard.project,
    title: liveBoard.title,
    updated_at: currentTs || allEvents[0]?.ts || liveBoard.updated_at || null,
    autonomy: liveBoard.autonomy || 'gated',
    orca_run_id: liveBoard.orca_run_id || null,
    current_stage: currentStage,
    stages,
    gates,
    columns: Array.isArray(liveBoard.columns) && liveBoard.columns.length
      ? liveBoard.columns.map((col) => ({ ...col }))
      : CANONICAL_COLUMNS.map((col) => ({ ...col })),
    cards: cardsList,
    reqs,
    workers: activeWorkers,
    events: sliceEvents,
    metrics: {
      total_cards: cardsList.length,
      done_cards: cardsList.filter((c) => c.column === 'done').length,
      total_subtasks: totalSubtasks,
      done_subtasks: doneSubtasks,
      must_reqs_total: mustReqs.length || Number(liveMetrics.must_reqs_total || 0),
      must_reqs_passed: mustReqs.filter((r) => r.status === 'passed').length,
      all_reqs_total: reqValues.length || Number(liveMetrics.all_reqs_total || 0),
      all_reqs_passed: reqValues.filter((r) => r.status === 'passed').length,
      review_rounds_total: reviewRoundsTotal,
      changes_requested_count: Math.max(changesRequestedEvents, changesRequestedCards),
      bugs_found: bugsFound,
      gaps_found: gapsFound,
      vendor_activity: vendorActivity,
      cross_reviews: crossReviews,
      estimated_cost_usd: estCost,
      workers_started: activeWorkers.length,
      total_duration_sec: totalDur,
    },
    _replayActiveCardId: sliceEvents.length > 0 ? (sliceEvents[sliceEvents.length - 1].card_id || null) : null,
  };
}

function stopReplayTimer() {
  if (state.replay.timerId !== null) {
    clearTimeout(state.replay.timerId);
    state.replay.timerId = null;
  }
}

function getReplayDelayMs() {
  const speed = Number(state.replay.speed) || 1;
  if (speed >= 4) return 180;
  if (speed >= 2) return 380;
  return 760;
}

function scheduleNextReplayTick() {
  stopReplayTimer();
  if (!state.replay.active || !state.replay.isPlaying) return;
  const total = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events.length : 0;
  if (state.replay.stepIndex >= total) {
    state.replay.isPlaying = false;
    renderReplayBar();
    return;
  }
  state.replay.timerId = setTimeout(() => {
    if (!state.replay.active || !state.replay.isPlaying) return;
    const maxSteps = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events.length : 0;
    if (state.replay.stepIndex < maxSteps) {
      setReplayStep(state.replay.stepIndex + 1, { keepPlaying: true });
      scheduleNextReplayTick();
    } else {
      state.replay.isPlaying = false;
      renderReplayBar();
    }
  }, getReplayDelayMs());
}

function setReplayStep(stepIndex, { keepPlaying = false } = {}) {
  const events = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events : [];
  const clamped = Math.max(0, Math.min(Number(stepIndex) || 0, events.length));
  if (!keepPlaying) {
    stopReplayTimer();
    state.replay.isPlaying = false;
  }
  state.replay.stepIndex = clamped;
  const snapBoard = buildBoardAtReplayStep(state.liveBoard, clamped);
  state.replay.activeCardId = snapBoard?._replayActiveCardId || null;
  renderBoardSnapshot(snapBoard);
}

function enterReplayMode() {
  if (!state.liveBoard) return;
  const events = Array.isArray(state.liveBoard.events) ? state.liveBoard.events : [];
  if (!events.length) return;
  stopReplayTimer();
  state.replay.active = true;
  state.replay.isPlaying = true;
  state.replay.stepIndex = 0;
  state.replay.lastRenderedStep = -1;
  setReplayStep(0, { keepPlaying: true });
  scheduleNextReplayTick();
}

function exitReplayMode() {
  stopReplayTimer();
  state.replay.active = false;
  state.replay.isPlaying = false;
  state.replay.stepIndex = 0;
  state.replay.activeCardId = null;
  state.replay.lastRenderedStep = -1;
  renderBoardSnapshot(state.liveBoard);
}

function toggleReplayPlay() {
  if (!state.replay.active) {
    enterReplayMode();
    return;
  }
  const total = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events.length : 0;
  if (state.replay.isPlaying) {
    stopReplayTimer();
    state.replay.isPlaying = false;
    renderReplayBar();
  } else {
    if (state.replay.stepIndex >= total) {
      setReplayStep(0, { keepPlaying: true });
    }
    state.replay.isPlaying = true;
    renderReplayBar();
    scheduleNextReplayTick();
  }
}

function pauseReplayIfPlaying() {
  if (state.replay.active && state.replay.isPlaying) {
    stopReplayTimer();
    state.replay.isPlaying = false;
    renderReplayBar();
  }
}

function renderReplayBar() {
  const bar = document.getElementById('replay-bar');
  const toggleBtn = document.getElementById('btn-replay-toggle');
  const totalEvents = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events.length : 0;

  if (toggleBtn) {
    toggleBtn.disabled = totalEvents === 0;
    toggleBtn.classList.toggle('is-active', state.replay.active);
    toggleBtn.setAttribute('aria-pressed', state.replay.active ? 'true' : 'false');
    toggleBtn.title = totalEvents === 0
      ? 'No recorded events available to replay yet'
      : state.replay.active
        ? 'Exit replay mode'
        : 'Interactive step-by-step run replay';
  }

  if (!bar) return;
  if (!state.replay.active) {
    bar.classList.add('is-hidden');
    return;
  }

  bar.classList.remove('is-hidden');

  const step = state.replay.stepIndex;
  const playBtn = document.getElementById('btn-replay-play');
  const playIcon = document.getElementById('replay-play-icon');
  const playLabel = document.getElementById('replay-play-label');
  const resetBtn = document.getElementById('btn-replay-reset');
  const prevBtn = document.getElementById('btn-replay-prev');
  const nextBtn = document.getElementById('btn-replay-next');
  const counter = document.getElementById('replay-step-counter');
  const scrubber = document.getElementById('replay-scrubber');
  const caption = document.getElementById('replay-caption');

  if (playBtn) playBtn.classList.toggle('is-playing', state.replay.isPlaying);
  if (playIcon) playIcon.textContent = state.replay.isPlaying ? '⏸' : '▶';
  if (playLabel) playLabel.textContent = state.replay.isPlaying ? 'Pause' : (step >= totalEvents ? 'Replay' : 'Play');
  if (resetBtn) resetBtn.disabled = step === 0;
  if (prevBtn) prevBtn.disabled = step <= 0;
  if (nextBtn) nextBtn.disabled = step >= totalEvents;

  if (counter) counter.textContent = `Step ${step} / ${totalEvents}`;
  if (scrubber) {
    scrubber.max = String(totalEvents);
    scrubber.value = String(step);
  }

  document.querySelectorAll('.replay-speed-btn').forEach((btn) => {
    btn.classList.toggle('is-active', Number(btn.dataset.replaySpeed) === state.replay.speed);
  });

  if (caption) {
    if (step === 0) {
      caption.innerHTML = `
        <span class="replay-caption-ts">[Step 0]</span>
        <span class="vendor-pill vendor-neutral">coordinator &middot; initial</span>
        <span class="meta-pill meta-mono">${escapeHtml(state.board?.current_stage || 'intake')}</span>
        <span class="action-pill">initial_state</span>
        <span class="replay-caption-msg">Run initialized — ${totalEvents} recorded events ready. Press Play, Step, or drag the scrubber.</span>
      `;
    } else {
      const ev = state.liveBoard.events[step - 1];
      const vendorPill = ev.vendor
        ? renderVendorPill(ev.vendor, ev.role || 'agent')
        : `<span class="vendor-pill vendor-neutral">${escapeHtml(ev.role || 'system')} &middot; factory</span>`;
      const cardBtn = ev.card_id
        ? `<button type="button" class="card-link-btn" data-open-card="${escapeHtml(ev.card_id)}" title="Inspect card ${escapeHtml(ev.card_id)}">${escapeHtml(ev.card_id)}</button>`
        : `<span class="code-chip">run-level</span>`;
      const artBtn = ev.artifact
        ? `<button type="button" class="artifact-btn" data-artifact-modal="${escapeHtml(ev.artifact)}" title="Preview ${escapeHtml(ev.artifact)}">&#128196; ${escapeHtml(ev.artifact)}</button>`
        : '';

      caption.innerHTML = `
        <span class="replay-caption-ts">[${escapeHtml(formatTimestamp(ev.ts))}]</span>
        ${vendorPill}
        ${ev.stage ? `<span class="meta-pill meta-mono">${escapeHtml(ev.stage)}</span>` : ''}
        ${cardBtn}
        ${ev.action ? `<span class="action-pill">${escapeHtml(ev.action)}</span>` : ''}
        <span class="replay-caption-msg">${formatBadgeTokens(escapeHtml(ev.message || ''))}</span>
        ${artBtn}
      `;
    }
  }
}

/* ---------- Render Pipeline ---------- */

function renderBoardSnapshot(board) {
  state.board = board;
  renderHeader();
  renderConnectionStatus();
  renderGlobalBanner();
  renderReplayBar();
  syncFilterOptions();
  renderActiveView();
  if (state.openCardId) renderCardDrawer();
  if (state.openReqId) renderReqModal();
  if (state.openArtifactPath) renderArtifactModal();
}

function applyBoardData(board) {
  state.liveBoard = board;
  if (state.replay.active) {
    const maxSteps = Array.isArray(board?.events) ? board.events.length : 0;
    const clamped = Math.min(state.replay.stepIndex, maxSteps);
    state.replay.stepIndex = clamped;
    const snapBoard = buildBoardAtReplayStep(board, clamped);
    state.replay.activeCardId = snapBoard?._replayActiveCardId || null;
    renderBoardSnapshot(snapBoard);
    return;
  }
  renderBoardSnapshot(board);
}

function renderConnectionStatus() {
  const pill = document.getElementById('connection-status');
  const label = document.getElementById('connection-label');
  if (!pill || !label) return;

  pill.className = 'status-pill';
  if (state.replay.active) {
    const total = Array.isArray(state.liveBoard?.events) ? state.liveBoard.events.length : 0;
    pill.classList.add('status-replay');
    label.textContent = `Replay · ${state.replay.stepIndex}/${total}`;
    return;
  }
  switch (state.mode) {
    case 'live':
      pill.classList.add('status-live');
      label.textContent = 'Live · SSE';
      break;
    case 'reconnecting':
      pill.classList.add('status-reconnecting');
      label.textContent = 'Reconnecting…';
      break;
    case 'snapshot':
      pill.classList.add('status-snapshot');
      label.textContent = 'Snapshot Mode (Offline)';
      break;
    case 'sample':
      pill.classList.add('status-sample');
      label.textContent = 'Sample Mode';
      break;
    case 'error':
      pill.classList.add('status-error');
      label.textContent = 'Disconnected';
      break;
    default:
      pill.classList.add('status-loading');
      label.textContent = 'Connecting…';
  }
}

function renderGlobalBanner() {
  const banner = document.getElementById('global-banner');
  if (!banner) return;
  if (!state.errorMessage) {
    banner.classList.add('is-hidden');
    banner.innerHTML = '';
    return;
  }
  banner.classList.remove('is-hidden');
  banner.innerHTML = `<span>${escapeHtml(state.errorMessage)}</span>`;
}

function renderHeader() {
  const b = state.board;
  if (!b) return;

  const slugEl = document.getElementById('header-project-slug');
  const titleEl = document.getElementById('header-title');
  const runValEl = document.getElementById('header-run-value');
  const autoEl = document.getElementById('header-autonomy');
  const stageEl = document.getElementById('header-stage');
  const updatedEl = document.getElementById('header-updated');
  const brandTitles = document.querySelector('.brand-titles');
  if (API_BASE && brandTitles && !document.getElementById('hub-back-link')) {
    const back = document.createElement('a');
    back.id = 'hub-back-link';
    back.className = 'hub-back-link';
    back.href = '/';
    back.textContent = '← All projects';
    brandTitles.parentElement?.insertBefore(back, brandTitles);
  }

  if (slugEl) slugEl.textContent = b.project || 'factory-project';
  if (titleEl) titleEl.textContent = b.title || b.project || 'Factory Farm';
  if (runValEl) runValEl.textContent = b.orca_run_id || 'none';

  if (autoEl) {
    const mode = String(b.autonomy || 'gated').toLowerCase();
    autoEl.textContent = mode.toUpperCase();
    autoEl.classList.remove('is-gated', 'is-autonomous');
    autoEl.classList.add(mode === 'autonomous' ? 'is-autonomous' : 'is-gated');
  }

  if (stageEl) {
    const stages = Array.isArray(b.stages) ? b.stages : [];
    const curStage = stages.find((s) =>
      s.id === b.current_stage || String(s.index) === String(b.current_stage) || s.label === b.current_stage,
    );
    stageEl.textContent = curStage ? curStage.label : (b.current_stage || 'Stage —');
  }

  if (updatedEl) {
    updatedEl.textContent = b.updated_at ? `Updated ${formatTimestamp(b.updated_at)}` : 'Updated —';
  }

  // Update tab badges
  const cards = Array.isArray(b.cards) ? b.cards : [];
  const stages = Array.isArray(b.stages) ? b.stages : [];
  const events = Array.isArray(b.events) ? b.events : [];
  const workers = Array.isArray(b.workers) ? b.workers : [];
  const doneStages = stages.filter((s) => s.status === 'done').length;

  const boardBadge = document.getElementById('tab-badge-board');
  const pipeBadge = document.getElementById('tab-badge-pipeline');
  const timeBadge = document.getElementById('tab-badge-timeline');
  const metBadge = document.getElementById('tab-badge-metrics');

  if (boardBadge) boardBadge.textContent = String(cards.length);
  if (pipeBadge) pipeBadge.textContent = `${doneStages}/${stages.length || 11}`;
  if (timeBadge) timeBadge.textContent = String(events.length);
  if (metBadge) metBadge.textContent = String(workers.length);
}

function syncFilterOptions() {
  const b = state.board;
  if (!b) return;
  const cards = Array.isArray(b.cards) ? b.cards : [];

  // Populate Epic filter dropdown while keeping selection
  const epicSelect = document.getElementById('filter-epic');
  if (epicSelect) {
    const prev = state.filters.epic;
    const epicsMap = new Map();
    for (const c of cards) {
      if (c.type === 'epic') {
        epicsMap.set(c.id, `${c.id}: ${c.title || ''}`);
      } else if (c.parent && !epicsMap.has(c.parent)) {
        epicsMap.set(c.parent, c.parent);
      }
    }
    const opts = [`<option value="all">All Epics</option>`];
    for (const [id, label] of epicsMap.entries()) {
      const selected = prev === id ? ' selected' : '';
      opts.push(`<option value="${escapeHtml(id)}"${selected}>${escapeHtml(label)}</option>`);
    }
    epicSelect.innerHTML = opts.join('');
    epicSelect.value = epicsMap.has(prev) ? prev : 'all';
    state.filters.epic = epicSelect.value;
  }

  // Populate Timeline stage filter dropdown while keeping selection
  const tlStage = document.getElementById('timeline-stage');
  if (tlStage) {
    const prev = state.filters.timelineStage;
    const stageSet = new Set();
    for (const s of (b.stages || [])) {
      if (s.id) stageSet.add(s.id);
    }
    for (const ev of (b.events || [])) {
      if (ev.stage) stageSet.add(ev.stage);
    }
    const opts = [`<option value="all">All Stages</option>`];
    for (const st of stageSet) {
      const selected = prev === st ? ' selected' : '';
      opts.push(`<option value="${escapeHtml(st)}"${selected}>${escapeHtml(st)}</option>`);
    }
    tlStage.innerHTML = opts.join('');
    tlStage.value = stageSet.has(prev) ? prev : 'all';
    state.filters.timelineStage = tlStage.value;
  }
}

function renderActiveView() {
  if (!state.board) return;
  if (state.activeTab === 'board') renderKanbanBoard();
  else if (state.activeTab === 'pipeline') renderPipelineView();
  else if (state.activeTab === 'timeline') renderTimelineView();
  else if (state.activeTab === 'metrics') renderMetricsView();
}

/* ---------- View 1: Kanban Board ---------- */

function cardMatchesFilters(card) {
  const f = state.filters;
  if (!f.showEpics && card.type === 'epic') return false;
  if (f.type !== 'all' && card.type !== f.type) return false;
  if (f.epic !== 'all') {
    const matchesEpic = card.id === f.epic || card.parent === f.epic;
    if (!matchesEpic) return false;
  }
  if (f.vendor !== 'all') {
    const activeVendor = normalizeVendor(card.agent?.vendor).key;
    const authorVendor = normalizeVendor(card.author_vendor).key;
    const reviewerVendor = normalizeVendor(card.reviewer_vendor).key;
    if (activeVendor !== f.vendor && authorVendor !== f.vendor && reviewerVendor !== f.vendor) {
      return false;
    }
  }
  if (f.search.trim()) {
    const q = f.search.trim().toLowerCase();
    const haystack = [
      card.id,
      card.title,
      card.type,
      card.parent,
      card.column,
      card.agent?.role,
      card.agent?.vendor,
      card.author_vendor,
      card.reviewer_vendor,
      ...(card.reqs || []),
      ...(card.artifacts || []),
      ...(card.subtasks || []).map((s) => `${s.id} ${s.title}`),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    if (!haystack.includes(q)) return false;
  }
  return true;
}

function renderVendorPill(vendorRaw, roleText = '') {
  const v = normalizeVendor(vendorRaw);
  const roleSuffix = roleText ? ` &middot; ${escapeHtml(roleText)}` : '';
  return `<span class="vendor-pill ${v.colorClass}"><span class="vendor-dot ${v.colorClass}"></span><span>${escapeHtml(v.short)}${roleSuffix}</span></span>`;
}

function renderReqChip(reqId) {
  const req = state.board?.reqs?.[reqId];
  const st = req?.status ? `status-${escapeHtml(req.status)}` : '';
  const titleAttr = req ? `${req.id}: ${req.title} [${req.priority}] (${req.status})` : reqId;
  return `<button type="button" class="req-chip ${st}" data-req-id="${escapeHtml(reqId)}" title="${escapeHtml(titleAttr)}"><span class="req-status-dot"></span><span>${escapeHtml(reqId)}</span></button>`;
}

function renderKanbanCard(card, allCardsById) {
  const typeCls = `type-${escapeHtml(card.type || 'task')}`;
  const selectedCls = state.openCardId === card.id ? ' is-selected' : '';
  const replayActiveCls = state.replay.active && state.replay.activeCardId === card.id ? ' card-replay-active' : '';

  // Subtask progress (or child tasks progress on epics without explicit subtasks)
  const subtasks = Array.isArray(card.subtasks) ? card.subtasks : [];
  let progDone = 0;
  let progTotal = subtasks.length;
  let progLabel = 'Subtasks';

  if (progTotal > 0) {
    progDone = subtasks.filter((s) => s.status === 'done').length;
  } else if (card.type === 'epic' && Array.isArray(card.children) && card.children.length > 0) {
    progLabel = 'Child Tasks';
    progTotal = card.children.length;
    progDone = card.children.filter((cid) => allCardsById.get(cid)?.column === 'done').length;
  }

  const pct = progTotal > 0 ? Math.round((progDone / progTotal) * 100) : 0;
  const fillCls = progTotal > 0 && progDone === progTotal
    ? 'is-complete'
    : card.column === 'changes_requested' || card.column === 'blocked'
      ? 'is-warn'
      : '';

  // Agent / Cross-review indicators
  const agentHtml = card.agent
    ? renderVendorPill(card.agent.vendor, card.agent.role)
    : card.author_vendor
      ? renderVendorPill(card.author_vendor, 'author')
      : '<span class="vendor-pill vendor-neutral">Unassigned</span>';

  let crossHtml = '';
  const hasCross = (card.review_round && card.review_round > 0) || (card.author_vendor && card.reviewer_vendor);
  if (hasCross) {
    const auth = card.author_vendor ? normalizeVendor(card.author_vendor) : null;
    const rev = card.reviewer_vendor ? normalizeVendor(card.reviewer_vendor) : null;
    const pairText = auth && rev
      ? `<span class="vendor-dot ${auth.colorClass}"></span>${escapeHtml(auth.short)} &rarr; <span class="vendor-dot ${rev.colorClass}"></span>${escapeHtml(rev.short)}`
      : 'Review';
    const roundText = card.review_round ? `<span class="round-badge ${card.review_round > 1 ? 'is-multi' : ''}">R${escapeHtml(card.review_round)}</span>` : '';
    crossHtml = `<span class="cross-review-pill" title="Cross-vendor review">${pairText} ${roundText}</span>`;
  }

  const reqs = Array.isArray(card.reqs) ? card.reqs : [];
  const reqsHtml = reqs.length
    ? `<div class="req-chips">${reqs.map(renderReqChip).join('')}</div>`
    : '';

  const elapsed = formatRelativeTime(card.started_at || card.updated_at, state.board?.updated_at);
  const artifactCount = Array.isArray(card.artifacts) ? card.artifacts.length : 0;
  const depsCount = Array.isArray(card.deps) ? card.deps.length : 0;

  return `
    <article class="card ${typeCls}${selectedCls}${replayActiveCls}" data-card-id="${escapeHtml(card.id)}" tabindex="0">
      <div class="card-top">
        <div class="card-id-group">
          <span class="card-id">${escapeHtml(card.id)}</span>
          <span class="type-badge ${typeCls}">${escapeHtml(card.type || 'task')}</span>
          ${card.parent ? `<span class="parent-chip" data-open-card="${escapeHtml(card.parent)}" title="Parent card">${escapeHtml(card.parent)}</span>` : ''}
        </div>
        ${card.size ? `<span class="size-pill">${escapeHtml(card.size)}</span>` : ''}
      </div>

      <div class="card-title">${escapeHtml(card.title)}</div>

      <div class="card-agent-row">
        ${agentHtml}
        ${crossHtml}
      </div>

      ${progTotal > 0 ? `
        <div class="subtask-progress">
          <div class="subtask-progress-meta">
            <span>${progLabel}</span>
            <span class="mono">${progDone}/${progTotal}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill ${fillCls}" style="width: ${pct}%"></div>
          </div>
        </div>
      ` : ''}

      ${reqsHtml}

      <div class="card-footer">
        <div class="card-footer-left">
          <span class="mini-stat" title="Elapsed time">&#9201; ${escapeHtml(elapsed)}</span>
          ${depsCount > 0 ? `<span class="mini-stat" title="Dependencies">&#9939; ${depsCount}</span>` : ''}
        </div>
        <div class="card-footer-right">
          ${artifactCount > 0 ? `<span class="mini-stat" title="Artifacts">&#128206; ${artifactCount}</span>` : ''}
        </div>
      </div>
    </article>
  `;
}

function updateBoardFilterSummary(filteredCards, allCards) {
  const summaryEl = document.getElementById('filter-summary');
  const resetBtn = document.getElementById('btn-reset-filters');
  const hasFilters = Boolean(
    state.filters.search.trim() ||
    state.filters.vendor !== 'all' ||
    state.filters.type !== 'all' ||
    state.filters.epic !== 'all' ||
    !state.filters.showEpics,
  );
  if (summaryEl) {
    summaryEl.textContent = hasFilters
      ? `Showing ${filteredCards.length} of ${allCards.length} cards`
      : `${allCards.length} cards`;
  }
  if (resetBtn) {
    resetBtn.classList.toggle('is-hidden', !hasFilters);
  }
  document.querySelectorAll('[data-board-layout]').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.boardLayout === state.boardLayout);
  });
}

/** Map kanban column → SDD flow node (02-sdd-flow.md). */
function cardFlowNodeId(card, currentStage) {
  const col = card.column || 'backlog';
  if (col === 'blocked') return 'needs_human';
  if (col === 'spec') {
    const early = normalizeStageKey(currentStage);
    if (early === 'intake' || early === 'grill_me') return early;
    return 'spec';
  }
  if (col === 'backlog') {
    const st = normalizeStageKey(currentStage);
    if (['intake', 'spec', 'grill_me'].includes(st)) return st || 'spec';
    return 'decompose';
  }
  const map = {
    ready: 'implement',
    in_progress: 'implement',
    review: 'code_review',
    changes_requested: 'implement',
    testing: 'qa',
    sdd_check: 'sdd_audit',
    done: 'report',
  };
  return map[col] || 'decompose';
}

function stageShortLabel(stageId) {
  const node = SDD_FLOW_GRAPH.nodes.find((n) => n.id === stageId);
  if (!node) return stageId;
  return String(node.title || stageId).replace(/^\d+[a-z]?\.\s*/, '').replace(/^G\d+:\s*/, 'G');
}

function openFlowPhase(phaseId) {
  state.flowPhaseId = phaseId || null;
  if (state.activeTab === 'board' && state.boardLayout === 'flow') renderBoardFlowGraph();
}

function renderFlowCardChip(card, stageId) {
  const vendor = card.agent?.vendor || card.author_vendor;
  const v = vendor ? normalizeVendor(vendor) : null;
  const selectedCls = state.openCardId === card.id ? ' is-selected' : '';
  const replayCls = state.replay.active && state.replay.activeCardId === card.id ? ' card-replay-active' : '';
  const colCls = `col-${escapeHtml(card.column || 'backlog')}`;
  const stageLabel = stageId ? stageShortLabel(stageId) : '';
  return `
    <button type="button" class="flow-card ${colCls}${selectedCls}${replayCls}" data-card-id="${escapeHtml(card.id)}" title="${escapeHtml(card.title || card.id)}">
      ${stageLabel ? `<span class="flow-card-stage">${escapeHtml(stageLabel)}</span>` : ''}
      <span class="flow-card-id">${escapeHtml(card.id)}</span>
      <span class="flow-card-title">${escapeHtml(card.title || '')}</span>
      ${v ? `<span class="vendor-dot ${v.colorClass}" title="${escapeHtml(v.label)}"></span>` : ''}
    </button>
  `;
}

function groupCardsByStage(filteredCards, currentStage) {
  const byNode = new Map(SDD_FLOW_GRAPH.nodes.map((n) => [n.id, []]));
  for (const card of filteredCards) {
    const nid = cardFlowNodeId(card, currentStage);
    if (!byNode.has(nid)) byNode.set(nid, []);
    byNode.get(nid).push(card);
  }
  return byNode;
}

function phaseStatus(phase, stagesById, gatesById, currentStage) {
  const cur = normalizeStageKey(currentStage);
  const infos = phase.stages.map((sid) => {
    const node = SDD_FLOW_GRAPH.nodes.find((n) => n.id === sid) || { id: sid, kind: 'stage' };
    return flowNodeStatus(node, stagesById, gatesById, currentStage);
  });
  const isCurrent = phase.stages.some((sid) => sid === cur || normalizeStageKey(sid) === cur)
    || infos.some((i) => i.isCurrent);
  const allDone = infos.every((i) => ['done', 'approved', 'skipped'].includes(i.status));
  const anyActive = infos.some((i) => i.status === 'in_progress');
  let status = 'pending';
  if (allDone) status = 'done';
  else if (anyActive || isCurrent) status = 'in_progress';
  return { status, isCurrent, label: phase.title, detail: phase.subtitle };
}

function renderPhaseOverview(filteredCards, stagesById, gatesById, currentStage) {
  const byNode = groupCardsByStage(filteredCards, currentStage);
  const maxCol = Math.max(...SDD_FLOW_PHASES.nodes.map((n) => n.col), 0);

  const nodesHtml = SDD_FLOW_PHASES.nodes.map((phase) => {
    const info = phaseStatus(phase, stagesById, gatesById, currentStage);
    const phaseCards = [];
    for (const sid of phase.stages) {
      for (const card of (byNode.get(sid) || [])) {
        phaseCards.push({ card, stageId: sid });
      }
    }
    const statusCls = `status-${escapeHtml(info.status)}${info.isCurrent ? ' is-current' : ''}`;
    const optionalCls = phase.optional ? ' is-optional' : '';
    const stagePills = phase.stages.map((sid) => {
      const node = SDD_FLOW_GRAPH.nodes.find((n) => n.id === sid);
      const st = flowNodeStatus(node || { id: sid, kind: 'stage' }, stagesById, gatesById, currentStage);
      const active = st.isCurrent ? ' is-active' : '';
      const done = ['done', 'approved', 'skipped'].includes(st.status) ? ' is-done' : '';
      return `<span class="phase-stage-pill${active}${done}" title="${escapeHtml(st.label)}">${escapeHtml(stageShortLabel(sid))}</span>`;
    }).join('');

    const chips = phaseCards.length
      ? `<div class="flow-card-list">${phaseCards.map(({ card, stageId }) => renderFlowCardChip(card, stageId)).join('')}</div>`
      : `<div class="flow-card-empty">No tasks in this phase</div>`;

    return `
      <article class="phase-block ${statusCls}${optionalCls}"
        data-graph-node="${escapeHtml(phase.id)}"
        data-open-phase="${escapeHtml(phase.id)}"
        style="grid-column: ${phase.col + 1}; grid-row: ${(phase.row || 0) + 1};"
        tabindex="0"
        role="button"
        aria-label="Open phase ${escapeHtml(phase.title)}">
        <div class="phase-block-top">
          <div>
            <div class="phase-block-kicker">${phase.optional ? 'Optional branch' : 'Phase'}</div>
            <div class="phase-block-title">${escapeHtml(phase.title)}</div>
            <div class="phase-block-sub">${escapeHtml(phase.subtitle)}</div>
          </div>
          <div class="phase-block-meta">
            <span class="node-card-count">${phaseCards.length}</span>
            <span class="phase-open-hint">Open →</span>
          </div>
        </div>
        <div class="phase-stage-strip">${stagePills}</div>
        ${chips}
      </article>
    `;
  }).join('');

  return `
    <div class="pipeline-graph-legend board-flow-legend">
      <span>Phases group linear stages · click a phase to zoom in</span>
      <span><i class="legend-line"></i> Forward</span>
      <span><i class="legend-line is-loop"></i> Optional UI branch</span>
    </div>
    <div id="board-flow-graph" class="pipeline-graph board-flow-graph is-phase-overview" style="--graph-cols: ${maxCol + 1};">
      <div class="pipeline-graph-canvas phase-overview-canvas">
        <svg id="board-flow-edges" class="pipeline-edges" aria-hidden="true"></svg>
        <div class="pipeline-nodes board-flow-nodes phase-overview-nodes">
          ${nodesHtml}
        </div>
      </div>
    </div>
  `;
}

function renderPhaseDrilldown(phase, filteredCards, stagesById, gatesById, currentStage) {
  const byNode = groupCardsByStage(filteredCards, currentStage);
  const stages = SDD_FLOW_GRAPH.nodes.filter((node) => phase.stages.includes(node.id));
  const columns = [...new Set(stages.map((node) => node.col))].sort((a, b) => a - b);
  const rows = [...new Set(stages.map((node) => node.row))].sort((a, b) => a - b);
  const detailNodes = stages.map((node) => ({
    ...node, col: columns.indexOf(node.col), row: rows.indexOf(node.row),
  }));

  const nodesHtml = detailNodes.map((node) => {
    const info = flowNodeStatus(node, stagesById, gatesById, currentStage);
    const cards = byNode.get(node.id) || [];
    const kindCls = `is-${node.kind}`;
    const statusCls = `status-${escapeHtml(info.status || 'pending')}${info.isCurrent ? ' is-current' : ''}`;
    const chips = cards.length
      ? `<div class="flow-card-list">${cards.map((c) => renderFlowCardChip(c, node.id)).join('')}</div>`
      : `<div class="flow-card-empty">—</div>`;
    return `
      <article class="graph-node flow-node ${kindCls} ${statusCls}"
        data-graph-node="${escapeHtml(node.id)}"
        style="grid-column: ${node.col + 1}; grid-row: ${node.row + 1};">
        <div class="graph-node-top">
          <span class="graph-node-id">${escapeHtml(node.id)}</span>
          <span class="node-card-count">${cards.length}</span>
        </div>
        <div class="graph-node-title">${escapeHtml(info.label)}</div>
        <div class="graph-node-meta"><span>${escapeHtml(info.detail)}</span></div>
        ${chips}
      </article>
    `;
  }).join('');

  const maxCol = columns.length - 1;

  return `
    <div class="flow-drill-bar">
      <button type="button" class="btn-ghost" data-flow-back="1">← All phases</button>
      <div class="flow-drill-title">
        <strong>${escapeHtml(phase.title)}</strong>
        <span class="mono">${escapeHtml(phase.subtitle)}</span>
      </div>
    </div>
    <div class="pipeline-graph-legend board-flow-legend">
      <span><i class="legend-line"></i> Forward</span>
      <span><i class="legend-line is-loop"></i> Loopback</span>
      <span>Tasks show the stage badge inside this phase</span>
    </div>
    <div id="board-flow-graph" class="pipeline-graph board-flow-graph is-phase-drill" style="--graph-cols: ${maxCol + 1};">
      <div class="pipeline-graph-canvas">
        <svg id="board-flow-edges" class="pipeline-edges" aria-hidden="true"></svg>
        <div class="pipeline-nodes board-flow-nodes">
          ${nodesHtml || '<div class="empty-state">No stages in this phase.</div>'}
        </div>
      </div>
    </div>
  `;
}

function renderBoardFlowGraph() {
  const b = state.board;
  const container = document.getElementById('kanban-columns');
  if (!b || !container) return;

  const allCards = Array.isArray(b.cards) ? b.cards : [];
  const filteredCards = allCards.filter(cardMatchesFilters);
  updateBoardFilterSummary(filteredCards, allCards);

  const stagesById = new Map((b.stages || []).map((s) => [s.id, s]));
  const gatesById = new Map((b.gates || []).map((g) => [g.id, g]));
  const currentStage = b.current_stage;

  const phase = state.flowPhaseId
    ? SDD_FLOW_PHASES.nodes.find((p) => p.id === state.flowPhaseId)
    : null;

  container.className = 'kanban-board is-flow-layout';
  if (phase) {
    container.innerHTML = renderPhaseDrilldown(phase, filteredCards, stagesById, gatesById, currentStage);
    let edges = SDD_FLOW_GRAPH.edges.filter(
      (e) => phase.stages.includes(e.from) && phase.stages.includes(e.to),
    );
    requestAnimationFrame(() => {
      drawFlowEdges('board-flow-graph', 'board-flow-edges', edges);
      requestAnimationFrame(() => drawFlowEdges('board-flow-graph', 'board-flow-edges', edges));
    });
  } else {
    container.innerHTML = renderPhaseOverview(filteredCards, stagesById, gatesById, currentStage);
    requestAnimationFrame(() => {
      drawFlowEdges('board-flow-graph', 'board-flow-edges', SDD_FLOW_PHASES.edges);
      requestAnimationFrame(() => drawFlowEdges('board-flow-graph', 'board-flow-edges', SDD_FLOW_PHASES.edges));
    });
  }

  if (state.replay.active && state.replay.activeCardId) {
    const activeEl = container.querySelector(`.flow-card[data-card-id="${cssEscape(state.replay.activeCardId)}"]`);
    if (activeEl?.scrollIntoView) {
      activeEl.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
    }
  }
}

function renderKanbanColumns() {
  const b = state.board;
  const container = document.getElementById('kanban-columns');
  if (!b || !container) return;

  const prevScrollLeft = container.scrollLeft;
  const prevColScrolls = new Map();
  container.querySelectorAll('.column-body[data-col-id]').forEach((el) => {
    prevColScrolls.set(el.dataset.colId, el.scrollTop);
  });

  const columns = Array.isArray(b.columns) && b.columns.length ? b.columns : CANONICAL_COLUMNS;
  const allCards = Array.isArray(b.cards) ? b.cards : [];
  const allCardsById = new Map(allCards.map((c) => [c.id, c]));
  const filteredCards = allCards.filter(cardMatchesFilters);

  const grouped = new Map(columns.map((col) => [col.id, []]));
  for (const card of filteredCards) {
    const colId = grouped.has(card.column) ? card.column : 'backlog';
    grouped.get(colId).push(card);
  }

  updateBoardFilterSummary(filteredCards, allCards);
  container.className = 'kanban-board';

  container.innerHTML = columns.map((col) => {
    const colCards = grouped.get(col.id) || [];
    const cardsHtml = colCards.length
      ? colCards.map((c) => renderKanbanCard(c, allCardsById)).join('')
      : `<div class="column-empty">No cards</div>`;

    const warnGlyph = col.id === 'blocked' ? '<span aria-hidden="true">&#9888;&#65039;</span>' : '';
    const doneGlyph = col.id === 'done' ? '<span aria-hidden="true">&#10003;</span>' : '';

    return `
      <section class="kanban-column" data-col-id="${escapeHtml(col.id)}">
        <header class="column-header">
          <div class="column-title-wrap">
            ${warnGlyph}${doneGlyph}
            <h2 class="column-title" title="${escapeHtml(col.label)}">${escapeHtml(col.label)}</h2>
          </div>
          <span class="column-count">${colCards.length}</span>
        </header>
        <div class="column-body" data-col-id="${escapeHtml(col.id)}">
          ${cardsHtml}
        </div>
      </section>
    `;
  }).join('');

  container.scrollLeft = prevScrollLeft;
  container.querySelectorAll('.column-body[data-col-id]').forEach((el) => {
    const savedTop = prevColScrolls.get(el.dataset.colId);
    if (savedTop) el.scrollTop = savedTop;
  });

  if (state.replay.active && state.replay.lastRenderedStep !== state.replay.stepIndex) {
    state.replay.lastRenderedStep = state.replay.stepIndex;
    if (state.replay.activeCardId) {
      const activeEl = container.querySelector(`.card[data-card-id="${cssEscape(state.replay.activeCardId)}"]`);
      if (activeEl && typeof activeEl.scrollIntoView === 'function') {
        activeEl.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
      }
    }
  }
}

function renderKanbanBoard() {
  if (state.boardLayout === 'flow') renderBoardFlowGraph();
  else renderKanbanColumns();
}

/* ---------- Shared SDD flow graph (docs/plan/02-sdd-flow.md) ---------- */

/** High-level phases: linear chunks + the one optional UI branch. */
const SDD_FLOW_PHASES = {
  nodes: [
    {
      id: 'phase_spec',
      col: 0,
      row: 0,
      title: '1. Spec',
      subtitle: 'Intake → Spec → Grill-me → G1',
      stages: ['intake', 'spec', 'grill_me', 'human_hq', 'G1'],
    },
    {
      id: 'phase_ui',
      col: 1,
      row: 0,
      title: '2. UI',
      subtitle: 'Only if UI changes · G-UI',
      optional: true,
      stages: ['ui_check', 'ui_design', 'ui_review', 'G-UI', 'needs_human'],
    },
    {
      id: 'phase_design',
      col: 2,
      row: 0,
      title: '3. Design',
      subtitle: 'Architecture → Review → G2',
      stages: ['design', 'design_review', 'G2'],
    },
    {
      id: 'phase_build',
      col: 3,
      row: 0,
      title: '4. Build',
      subtitle: 'Decompose → Implement → QA → Report → G3',
      stages: ['decompose', 'implement', 'code_review', 'qa', 'sdd_audit', 'report', 'G3'],
    },
  ],
  edges: [
    { from: 'phase_spec', to: 'phase_ui', label: 'UI yes' },
    { from: 'phase_spec', to: 'phase_design', route: 'above', label: 'UI no', kind: 'skip' },
    { from: 'phase_ui', to: 'phase_design', label: 'approved' },
    { from: 'phase_design', to: 'phase_build' },
  ],
};

/** Detailed stage topology (phase drill-down + Pipeline tab). */
const SDD_FLOW_GRAPH = {
  nodes: [
    { id: 'intake', kind: 'stage', col: 0, row: 0, title: '0. Intake' },
    { id: 'spec', kind: 'stage', col: 1, row: 0, title: '1. Spec' },
    { id: 'grill_me', kind: 'stage', col: 2, row: 0, title: '2. Grill-me' },
    { id: 'G1', kind: 'gate', col: 3, row: 0, title: 'G1: Spec Approved' },
    { id: 'ui_check', kind: 'decision', col: 3, row: 1, title: 'UI touched?' },
    { id: 'design', kind: 'stage', col: 1, row: 3, title: '3. Design' },
    { id: 'design_review', kind: 'stage', col: 2, row: 3, title: '3a. Design Review' },
    { id: 'G2', kind: 'gate', col: 3, row: 3, title: 'G2: Design Approved' },

    { id: 'human_hq', kind: 'human', col: 2, row: 1, title: 'Human answers' },
    { id: 'ui_design', kind: 'stage', col: 3, row: 2, title: '2a. UI Designer', stageId: 'ui_design' },
    { id: 'ui_review', kind: 'stage', col: 2, row: 2, title: 'UI Review', stageId: 'ui_review' },
    { id: 'G-UI', kind: 'gate', col: 1, row: 2, title: 'G-UI: Variant pick' },
    { id: 'needs_human', kind: 'sink', col: 0, row: 2, title: 'Needs Human' },

    { id: 'decompose', kind: 'stage', col: 3, row: 4, title: '4. Decompose' },
    { id: 'implement', kind: 'stage', col: 2, row: 4, title: '5. Implement' },
    { id: 'code_review', kind: 'stage', col: 1, row: 4, title: '6. Code Review' },
    { id: 'qa', kind: 'stage', col: 0, row: 4, title: '7. QA' },
    { id: 'sdd_audit', kind: 'stage', col: 0, row: 5, title: '8. SDD Audit' },
    { id: 'report', kind: 'stage', col: 1, row: 5, title: '9. Report' },
    { id: 'G3', kind: 'gate', col: 2, row: 5, title: 'G3: Release' },
  ],
  edges: [
    { from: 'intake', to: 'spec' },
    { from: 'spec', to: 'grill_me' },
    { from: 'grill_me', to: 'G1', label: 'no blockers' },
    { from: 'grill_me', to: 'human_hq', kind: 'loop', label: 'questions' },
    { from: 'human_hq', to: 'spec', kind: 'loop', route: 'across-up', label: 'answers' },
    { from: 'G1', to: 'ui_check' },
    { from: 'ui_check', to: 'design', route: 'bypass', label: 'No' },
    { from: 'ui_check', to: 'ui_design', route: 'down', label: 'Yes' },
    { from: 'ui_design', to: 'ui_review' },
    { from: 'ui_review', to: 'ui_design', kind: 'loop', route: 'above', label: 'notes' },
    { from: 'ui_review', to: 'G-UI' },
    { from: 'G-UI', to: 'ui_design', kind: 'loop', route: 'above', lane: 1, label: 'rework' },
    { from: 'G-UI', to: 'design', label: 'approved' },
    { from: 'G-UI', to: 'needs_human', label: 'reject' },
    { from: 'design', to: 'design_review' },
    { from: 'design_review', to: 'G2' },
    { from: 'design_review', to: 'design', kind: 'loop', route: 'above', label: 'changes' },
    { from: 'G2', to: 'decompose', route: 'down' },
    { from: 'decompose', to: 'implement' },
    { from: 'implement', to: 'code_review' },
    { from: 'code_review', to: 'qa' },
    { from: 'code_review', to: 'implement', kind: 'loop', route: 'above', label: 'revise' },
    { from: 'qa', to: 'sdd_audit' },
    { from: 'qa', to: 'implement', kind: 'loop', route: 'above', lane: 1, label: 'bugs' },
    { from: 'sdd_audit', to: 'report' },
    { from: 'sdd_audit', to: 'implement', kind: 'loop', route: 'between', label: 'gaps' },
    { from: 'sdd_audit', to: 'spec', kind: 'loop', route: 'outside', label: 'spec-change' },
    { from: 'report', to: 'G3' },
  ],
};

const PIPELINE_GRAPH = SDD_FLOW_GRAPH;

function flowNodeStatus(node, stagesById, gatesById, currentStage) {
  const cur = normalizeStageKey(currentStage);
  if (node.kind === 'gate') {
    const gate = gatesById.get(node.id) || {};
    return {
      status: gate.status || 'pending',
      label: node.title || gate.title || node.id,
      detail: gate.decided_at
        ? `Decided ${formatTimestamp(gate.decided_at)}`
        : (gate.stage ? `After ${gate.stage}` : 'Awaiting decision'),
      artifact: null,
      loops: 0,
      duration: null,
      isCurrent: false,
    };
  }
  if (node.kind === 'decision') {
    const g1 = gatesById.get('G1') || {};
    const gui = gatesById.get('G-UI') || {};
    const afterG1 = g1.status === 'approved' || g1.status === 'done';
    let status = 'pending';
    if (afterG1 && (gui.status || stagesById.get('ui_design') || stagesById.get('design')?.status === 'in_progress' || stagesById.get('design')?.status === 'done')) {
      status = gui.status && gui.status !== 'skipped' ? 'in_progress' : (stagesById.get('design') ? 'done' : 'pending');
    }
    if (gui.status === 'skipped' || (afterG1 && stagesById.get('design') && !gui.status)) status = 'done';
    return {
      status,
      label: node.title || 'UI touched?',
      detail: status === 'done' ? 'Branch resolved' : 'Conditional UI path',
      artifact: null,
      loops: 0,
      duration: null,
      isCurrent: afterG1 && status === 'in_progress',
    };
  }
  if (node.kind === 'human') {
    const grill = stagesById.get('grill_me') || {};
    const status = grill.status === 'in_progress' ? 'in_progress' : (grill.status === 'done' ? 'done' : 'pending');
    return {
      status,
      label: node.title || 'Human answers',
      detail: 'Grill-me Q&A loop',
      artifact: null,
      loops: 0,
      duration: null,
      isCurrent: cur === 'grill_me' && status === 'in_progress',
    };
  }
  if (node.kind === 'sink') {
    const blocked = (state.board?.cards || []).filter((c) => c.column === 'blocked').length;
    return {
      status: blocked > 0 ? 'in_progress' : 'pending',
      label: node.title || 'Needs Human',
      detail: blocked > 0 ? `${blocked} blocked card${blocked > 1 ? 's' : ''}` : 'Escalation sink',
      artifact: null,
      loops: 0,
      duration: null,
      isCurrent: blocked > 0,
    };
  }
  const stageKey = node.stageId || node.id;
  const st = stagesById.get(stageKey) || {};
  const isCurrent = st.id === currentStage
    || String(st.index) === String(currentStage)
    || normalizeStageKey(st.id) === cur
    || stageKey === cur;
  return {
    status: st.status || 'pending',
    label: node.title || st.label || node.id,
    detail: st.started_at
      ? `${formatDuration(st.duration_sec)}${st.completed_at ? ' · done' : ' · running'}`
      : 'Not started',
    artifact: st.artifact || null,
    loops: Number(st.loops || 0),
    duration: st.duration_sec,
    isCurrent,
  };
}

function drawFlowEdges(graphId, svgId, edgeSet = SDD_FLOW_GRAPH.edges) {
  const graph = document.getElementById(graphId);
  const canvas = graph?.querySelector('.pipeline-graph-canvas');
  const svg = document.getElementById(svgId);
  const nodes = graph?.querySelector('.pipeline-nodes');
  if (!graph || !canvas || !svg || !nodes) return;

  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  svg.setAttribute('width', String(width));
  svg.setAttribute('height', String(height));

  const markerPrefix = `${svgId}-`;

  const centerOf = (id) => {
    const el = canvas.querySelector(`[data-graph-node="${cssEscape(id)}"]`);
    if (!el) return null;
    const g = canvas.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    return {
      x: r.left - g.left + r.width / 2,
      y: r.top - g.top + r.height / 2,
      w: r.width,
      h: r.height,
      left: r.left - g.left,
      right: r.right - g.left,
      top: r.top - g.top,
      bottom: r.bottom - g.top,
    };
  };

  const parts = [];
  for (const edge of edgeSet) {
    const a = centerOf(edge.from);
    const b = centerOf(edge.to);
    if (!a || !b) continue;
    const loop = edge.kind === 'loop' || edge.kind === 'skip';
    let points;
    let labelSegment = 0;
    if (edge.route === 'above') {
      const rail = Math.min(a.top, b.top) - 24 - (edge.lane || 0) * 24;
      const offset = 18 + (edge.lane || 0) * 18;
      points = [[a.x + offset, a.top], [a.x + offset, rail], [b.x + offset, rail], [b.x + offset, b.top]];
      labelSegment = 1;
    } else if (edge.route === 'outside') {
      points = [[a.left, a.y], [14, a.y], [14, 18], [b.x, 18], [b.x, b.top]];
      labelSegment = 2;
    } else if (edge.route === 'bypass') {
      const rail = a.right + 32;
      const entryY = b.top - 64;
      points = [[a.right, a.y], [rail, a.y], [rail, entryY], [b.x - 30, entryY], [b.x - 30, b.top]];
      labelSegment = 2;
    } else if (edge.route === 'between') {
      const rail = (a.top + b.bottom) / 2;
      points = [[a.x + 30, a.top], [a.x + 30, rail], [b.x, rail], [b.x, b.bottom]];
      labelSegment = 1;
    } else if (edge.route === 'across-up') {
      points = [[a.left, a.y], [b.x, a.y], [b.x, b.bottom]];
    } else if (Math.abs(a.x - b.x) < 1) {
      const down = b.y > a.y;
      points = [[a.x, down ? a.bottom : a.top], [b.x, down ? b.top : b.bottom]];
    } else {
      const right = b.x > a.x;
      points = [[right ? a.right : a.left, a.y], [right ? b.left : b.right, b.y]];
    }
    const path = points.map(([x, y], i) => `${i ? 'L' : 'M'} ${x} ${y}`).join(' ');
    const cls = loop ? 'pipeline-edge is-loop' : 'pipeline-edge';
    parts.push(`<path class="${cls}" d="${path}" marker-end="url(#${markerPrefix}arrow${loop ? '-loop' : ''})" />`);
    if (edge.label) {
      const [[x1, y1], [x2, y2]] = points.slice(labelSegment, labelSegment + 2);
      const vertical = x1 === x2;
      const x = (x1 + x2) / 2 + (vertical ? 8 : 0);
      const y = (y1 + y2) / 2 - (vertical ? 0 : 7);
      parts.push(`<text class="pipeline-edge-label" x="${x}" y="${y}" text-anchor="${vertical ? 'start' : 'middle'}">${escapeHtml(edge.label)}</text>`);
    }
  }
  svg.innerHTML = `
    <defs>
      <marker id="${markerPrefix}arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(148,163,184,0.85)"></path>
      </marker>
      <marker id="${markerPrefix}arrow-loop" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(245,158,11,0.9)"></path>
      </marker>
    </defs>
    ${parts.join('\n')}
  `;
}

function drawPipelineEdges() {
  drawFlowEdges('pipeline-graph', 'pipeline-edges');
}

function renderPipelineView() {
  const b = state.board;
  const root = document.getElementById('pipeline-content');
  if (!b || !root) return;

  const stages = [...(Array.isArray(b.stages) ? b.stages : [])].sort((a, c) => (a.index ?? 0) - (c.index ?? 0));
  const gates = Array.isArray(b.gates) ? b.gates : [];
  const stagesById = new Map(stages.map((s) => [s.id, s]));
  const gatesById = new Map(gates.map((g) => [g.id, g]));
  const doneCount = stages.filter((s) => s.status === 'done').length;
  const pct = stages.length ? Math.round((doneCount / stages.length) * 100) : 0;

  const maxCol = Math.max(...SDD_FLOW_GRAPH.nodes.map((n) => n.col), 0);
  const maxRow = Math.max(...SDD_FLOW_GRAPH.nodes.map((n) => n.row), 0);

  const nodesHtml = SDD_FLOW_GRAPH.nodes.map((node) => {
    const info = flowNodeStatus(node, stagesById, gatesById, b.current_stage);
    const kindCls = `is-${node.kind}`;
    const statusCls = `status-${escapeHtml(info.status || 'pending')}${info.isCurrent ? ' is-current' : ''}`;
    const loopsBadge = info.loops > 0
      ? `<span class="loop-pill">${escapeHtml(info.loops)} loop${info.loops > 1 ? 's' : ''}</span>`
      : '';
    const artifactBtn = info.artifact
      ? `<button type="button" class="artifact-btn" data-artifact-modal="${escapeHtml(info.artifact)}" title="Preview ${escapeHtml(info.artifact)}">&#128196; ${escapeHtml(info.artifact)}</button>`
      : '';

    return `
      <article class="graph-node ${kindCls} ${statusCls}"
        data-graph-node="${escapeHtml(node.id)}"
        style="grid-column: ${node.col + 1}; grid-row: ${node.row + 1};">
        <div class="graph-node-top">
          <span class="graph-node-id">${escapeHtml(node.id)}</span>
          <span class="status-badge ${statusClass(info.status)}">${escapeHtml(formatStatusLabel(info.status))}</span>
        </div>
        <div class="graph-node-title">${escapeHtml(info.label)}</div>
        <div class="graph-node-meta">
          <span>${escapeHtml(info.detail)}</span>
          ${loopsBadge}
        </div>
        ${artifactBtn}
      </article>
    `;
  }).join('');

  root.innerHTML = `
    <div class="pipeline-header-card">
      <div class="pipeline-progress-wrap">
        <div class="pipeline-progress-title">
          <span>SDD Flow (02-sdd-flow)</span>
          <span class="mono">${doneCount} / ${stages.length || 11} stages complete (${pct}%)</span>
        </div>
        <div class="progress-track" style="height: 8px;">
          <div class="progress-fill ${pct === 100 ? 'is-complete' : ''}" style="width: ${pct}%"></div>
        </div>
      </div>
      <div class="meta-pill">
        <span>Active Stage:</span>
        <strong class="mono">${escapeHtml(b.current_stage || '—')}</strong>
      </div>
    </div>

    <div class="pipeline-graph-legend">
      <span><i class="legend-line"></i> Forward</span>
      <span><i class="legend-line is-loop"></i> Loopback</span>
      <span><i class="legend-gate"></i> Human gate</span>
      <span><i class="legend-decision"></i> Decision</span>
      <span><i class="legend-current"></i> Current stage</span>
    </div>

    <div id="pipeline-graph" class="pipeline-graph" style="--graph-cols: ${maxCol + 1}; --graph-rows: ${maxRow + 1};">
      <div class="pipeline-graph-canvas">
        <svg id="pipeline-edges" class="pipeline-edges" aria-hidden="true"></svg>
        <div class="pipeline-nodes">
          ${nodesHtml || '<div class="empty-state">No stages reported.</div>'}
        </div>
      </div>
    </div>
  `;

  requestAnimationFrame(() => {
    drawPipelineEdges();
    requestAnimationFrame(drawPipelineEdges);
  });
}

/* ---------- View 3: Live Timeline ---------- */

function renderTimelineView() {
  const b = state.board;
  const feed = document.getElementById('timeline-feed');
  const countEl = document.getElementById('timeline-count');
  if (!b || !feed) return;

  const rawEvents = Array.isArray(b.events) ? b.events : [];
  // Reverse chronological sort (preserving newest-first tie-break)
  const sorted = rawEvents
    .map((ev, idx) => ({ ev, idx, ms: Date.parse(ev.ts || '') || 0 }))
    .sort((a, c) => (c.ms - a.ms) || (c.idx - a.idx))
    .map((x) => x.ev);

  const stageFilter = state.filters.timelineStage;
  const vendorFilter = state.filters.timelineVendor;
  const q = state.filters.timelineSearch.trim().toLowerCase();

  const filtered = sorted.filter((ev) => {
    if (stageFilter !== 'all' && ev.stage !== stageFilter) return false;
    if (vendorFilter !== 'all' && normalizeVendor(ev.vendor).key !== vendorFilter) return false;
    if (q) {
      const text = [ev.stage, ev.card_id, ev.role, ev.vendor, ev.action, ev.message, ev.artifact]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      if (!text.includes(q)) return false;
    }
    return true;
  });

  if (countEl) {
    countEl.textContent = `${filtered.length} of ${rawEvents.length} events`;
  }

  if (!filtered.length) {
    feed.innerHTML = `<div class="empty-state">No timeline events match the active filters.</div>`;
    return;
  }

  const itemsHtml = filtered.map((ev) => {
    const vBadge = ev.vendor ? renderVendorPill(ev.vendor, ev.role || '') : `<span class="vendor-pill">${escapeHtml(ev.role || 'system')}</span>`;
    const cardBtn = ev.card_id
      ? `<button type="button" class="card-link-btn" data-open-card="${escapeHtml(ev.card_id)}">${escapeHtml(ev.card_id)}</button>`
      : '';
    const artBtn = ev.artifact
      ? `<button type="button" class="artifact-btn" data-artifact-modal="${escapeHtml(ev.artifact)}">&#128196; ${escapeHtml(ev.artifact)}</button>`
      : '';
    const msgHtml = formatBadgeTokens(escapeHtml(ev.message || ''));

    return `
      <article class="timeline-item">
        <div class="timeline-ts">
          <span>${escapeHtml(formatTimestamp(ev.ts))}</span>
          <span class="timeline-rel">${escapeHtml(formatRelativeTime(ev.ts, b.updated_at))} ago</span>
        </div>
        <div class="timeline-body">
          <div class="timeline-badges">
            ${ev.stage ? `<span class="meta-pill meta-mono">${escapeHtml(ev.stage)}</span>` : ''}
            ${vBadge}
            ${ev.action ? `<span class="action-pill">${escapeHtml(ev.action)}</span>` : ''}
            ${cardBtn}
          </div>
          <div class="timeline-msg">${msgHtml}</div>
          ${artBtn ? `<div>${artBtn}</div>` : ''}
        </div>
      </article>
    `;
  }).join('');

  feed.innerHTML = `<div class="timeline-list">${itemsHtml}</div>`;
}

/* ---------- View 4: Agents & Metrics ---------- */

function renderMetricsView() {
  const b = state.board;
  const root = document.getElementById('metrics-content');
  if (!b || !root) return;

  const m = b.metrics || {};
  const mustTotal = Number(m.must_reqs_total || 0);
  const mustPassed = Number(m.must_reqs_passed || 0);
  const mustPct = mustTotal > 0 ? Math.round((mustPassed / mustTotal) * 100) : 0;

  const allTotal = Number(m.all_reqs_total || 0);
  const allPassed = Number(m.all_reqs_passed || 0);

  const totalCards = Number(m.total_cards ?? (b.cards || []).length);
  const doneCards = Number(m.done_cards ?? (b.cards || []).filter((c) => c.column === 'done').length);

  const totalSub = Number(m.total_subtasks || 0);
  const doneSub = Number(m.done_subtasks || 0);

  const reviewRounds = Number(m.review_rounds_total || 0);
  const changesReq = Number(m.changes_requested_count || 0);
  const bugsFound = Number(m.bugs_found || 0);
  const gapsFound = Number(m.gaps_found || 0);
  const estCost = typeof m.estimated_cost_usd === 'number'
    ? `$${m.estimated_cost_usd.toFixed(2)}`
    : 'Unknown';
  const totalDur = Number(m.total_duration_sec || 0);

  // Vendor activity bars
  const va = m.vendor_activity || {};
  const claudeCount = Number(va.claude || 0);
  const codexCount = Number(va.codex || 0);
  const geminiCount = Number(va.antigravity || 0);
  const cursorCount = Number(va.cursor || 0);
  const vaSum = claudeCount + codexCount + geminiCount + cursorCount;

  const vendorRows = [
    { key: 'claude', label: 'Anthropic Claude', count: claudeCount, cls: 'vendor-claude' },
    { key: 'codex', label: 'OpenAI Codex / GPT', count: codexCount, cls: 'vendor-codex' },
    { key: 'antigravity', label: 'Google Gemini', count: geminiCount, cls: 'vendor-antigravity' },
    { key: 'cursor', label: 'Cursor', count: cursorCount, cls: 'vendor-cursor' },
  ].map((row) => {
    const share = vaSum > 0 ? Math.round((row.count / vaSum) * 100) : 0;
    return `
      <div class="vendor-bar-row">
        <div class="vendor-bar-meta">
          <span class="legend-item"><span class="vendor-dot ${row.cls}"></span><strong>${escapeHtml(row.label)}</strong></span>
          <span class="mono">${row.count} events (${share}%)</span>
        </div>
        <div class="bar-track">
          <div class="bar-fill ${row.cls}" style="width: ${share}%"></div>
        </div>
      </div>
    `;
  }).join('');

  // Cross-vendor review matrix
  const crossReviews = Array.isArray(m.cross_reviews) ? m.cross_reviews : [];
  const crossRowsHtml = crossReviews.length
    ? crossReviews.map((cr) => `
      <tr>
        <td><button type="button" class="card-link-btn" data-open-card="${escapeHtml(cr.task_id)}">${escapeHtml(cr.task_id)}</button></td>
        <td>${renderVendorPill(cr.author)}</td>
        <td>${renderVendorPill(cr.reviewer)}</td>
        <td class="mono">${escapeHtml(cr.rounds ?? 1)}</td>
        <td><span class="status-badge ${statusClass(cr.verdict)}">${escapeHtml(formatStatusLabel(cr.verdict))}</span></td>
      </tr>
    `).join('')
    : `<tr><td colspan="5">No cross-vendor reviews recorded yet.</td></tr>`;

  // Orca workers
  const workers = Array.isArray(b.workers) ? b.workers : [];
  const workerRowsHtml = workers.length
    ? workers.map((w) => `
      <tr>
        <td class="mono">${escapeHtml(w.dispatchId || '—')}</td>
        <td>${w.taskId ? `<button type="button" class="card-link-btn" data-open-card="${escapeHtml(w.taskId)}">${escapeHtml(w.taskId)}</button>` : '—'}</td>
        <td>${renderVendorPill(w.agent)}</td>
        <td><span class="status-badge ${statusClass(w.terminalState)}">${escapeHtml(formatStatusLabel(w.terminalState))}</span></td>
        <td class="mono">${escapeHtml(w.worktree || '—')}</td>
      </tr>
    `).join('')
    : `<tr><td colspan="5">${b.orca_sync?.workers === 'unavailable'
      ? 'Orca worker feed is unavailable.'
      : 'No active Orca workers reported.'}</td></tr>`;

  // Requirements traceability matrix preview
  const reqEntries = Object.values(b.reqs || {});
  const reqRowsHtml = reqEntries.length
    ? reqEntries.map((r) => `
      <tr>
        <td>${renderReqChip(r.id)}</td>
        <td><span class="priority-badge priority-${escapeHtml(r.priority || 'SHOULD')}">${escapeHtml(r.priority || 'SHOULD')}</span></td>
        <td>${escapeHtml(r.title || '')}</td>
        <td class="mono">${(r.covered_by_tasks || []).length}</td>
        <td class="mono">${(r.covered_by_tests || []).length}</td>
        <td><span class="status-badge ${statusClass(r.status)}">${escapeHtml(formatStatusLabel(r.status))}</span></td>
      </tr>
    `).join('')
    : `<tr><td colspan="6">No requirements parsed in board.reqs yet.</td></tr>`;

  root.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card">
        <span class="kpi-label">MUST REQ Coverage</span>
        <span class="kpi-value">${mustPct}%</span>
        <div class="progress-track"><div class="progress-fill ${mustPct === 100 ? 'is-complete' : ''}" style="width:${mustPct}%"></div></div>
        <span class="kpi-sub">${mustPassed}/${mustTotal} MUST &middot; ${allPassed}/${allTotal} total REQs</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">Tasks Completed</span>
        <span class="kpi-value">${doneCards}/${totalCards}</span>
        <span class="kpi-sub">${totalCards > 0 ? Math.round((doneCards / totalCards) * 100) : 0}% of board cards in Done</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">Subtasks Completed</span>
        <span class="kpi-value">${doneSub}/${totalSub}</span>
        <span class="kpi-sub">${totalSub > 0 ? Math.round((doneSub / totalSub) * 100) : 0}% granular checklist done</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">Review Rounds</span>
        <span class="kpi-value">${reviewRounds}</span>
        <span class="kpi-sub">${changesReq} changes_requested bounce-backs</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">Bugs / Gaps Caught</span>
        <span class="kpi-value">${bugsFound} / ${gapsFound}</span>
        <span class="kpi-sub">${bugsFound} QA bugs &middot; ${gapsFound} SDD gaps</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">Est. Cost &amp; Duration</span>
        <span class="kpi-value">${escapeHtml(estCost)}</span>
        <span class="kpi-sub">Total pipeline time: ${escapeHtml(formatDuration(totalDur))}</span>
      </div>
    </div>

    <div class="analytics-grid">
      <section class="panel-card" style="margin-bottom:0;">
        <h3 class="panel-card-title">
          <span>Vendor Activity Distribution</span>
          <span class="mono" style="font-size:11px; color:var(--text-muted);">${vaSum} total actions</span>
        </h3>
        <div class="vendor-bars">
          ${vendorRows}
        </div>
      </section>

      <section class="panel-card" style="margin-bottom:0;">
        <h3 class="panel-card-title">
          <span>Cross-Vendor Review Matrix</span>
          <span class="mono" style="font-size:11px; color:var(--text-muted);">${crossReviews.length} reviewed</span>
        </h3>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Task</th>
                <th>Author</th>
                <th>Reviewer</th>
                <th>Rounds</th>
                <th>Verdict</th>
              </tr>
            </thead>
            <tbody>${crossRowsHtml}</tbody>
          </table>
        </div>
      </section>
    </div>

    <section class="panel-card">
      <h3 class="panel-card-title">
        <span>Orca Workers</span>
        <span class="mono" style="font-size:11px; color:var(--text-muted);">${workers.length} dispatches</span>
      </h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Dispatch ID</th>
              <th>Task ID</th>
              <th>Agent</th>
              <th>Terminal State</th>
              <th>Worktree</th>
            </tr>
          </thead>
          <tbody>${workerRowsHtml}</tbody>
        </table>
      </div>
    </section>

    <section class="panel-card">
      <h3 class="panel-card-title">
        <span>Requirements Traceability Matrix</span>
        <span class="mono" style="font-size:11px; color:var(--text-muted);">${reqEntries.length} requirements</span>
      </h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>REQ</th>
              <th>Priority</th>
              <th>Title</th>
              <th>Tasks</th>
              <th>Tests</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>${reqRowsHtml}</tbody>
        </table>
      </div>
    </section>
  `;
}

/* ---------- Card & Artifact Slide-Over Drawer ---------- */

async function openCardDrawer(cardId) {
  pauseReplayIfPlaying();
  state.openCardId = cardId;
  state.drawerArtifactPath = null;
  renderCardDrawer();
  // Highlight selected card on board without full layout jump
  if (state.activeTab === 'board') {
    document.querySelectorAll('.card.is-selected').forEach((el) => el.classList.remove('is-selected'));
    const cardEl = document.querySelector(
      `.card[data-card-id="${cssEscape(cardId)}"], .flow-card[data-card-id="${cssEscape(cardId)}"]`,
    );
    if (cardEl) cardEl.classList.add('is-selected');
  }
}

function closeCardDrawer() {
  state.openCardId = null;
  state.drawerArtifactPath = null;
  const backdrop = document.getElementById('drawer-backdrop');
  const drawer = document.getElementById('card-drawer');
  if (backdrop) backdrop.hidden = true;
  if (drawer) drawer.hidden = true;
  document.querySelectorAll('.card.is-selected').forEach((el) => el.classList.remove('is-selected'));
}

async function selectDrawerArtifact(relpath) {
  state.drawerArtifactPath = relpath;
  renderDrawerArtifactReader(relpath, { loading: true });
  const result = await fetchArtifactContent(relpath);
  if (state.openCardId && state.drawerArtifactPath === relpath) {
    renderDrawerArtifactReader(relpath, { loading: false, ...result });
  }
}

function renderDrawerArtifactReader(relpath, payload) {
  const readerWrap = document.getElementById('drawer-artifact-reader');
  if (!readerWrap) return;

  // Highlight active artifact button
  document.querySelectorAll('#drawer-artifacts-list .artifact-btn').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.drawerArtifact === relpath);
  });

  if (!relpath) {
    readerWrap.innerHTML = '';
    return;
  }

  let bodyHtml = '';
  if (payload.loading) {
    bodyHtml = '<div class="empty-state">Loading artifact Markdown&hellip;</div>';
  } else if (payload.error) {
    bodyHtml = `<div class="empty-state">${escapeHtml(payload.error)}</div>`;
  } else {
    bodyHtml = `<div class="md-body">${renderMarkdown(payload.content)}</div>`;
  }

  readerWrap.innerHTML = `
    <div class="artifact-reader">
      <div class="artifact-reader-bar">
        <span>&#128196; ${escapeHtml(relpath)}</span>
        <button type="button" class="btn-ghost" id="btn-close-drawer-artifact">Close Reader</button>
      </div>
      <div class="artifact-reader-body">${bodyHtml}</div>
    </div>
  `;
}

function renderCardDrawer() {
  const backdrop = document.getElementById('drawer-backdrop');
  const drawer = document.getElementById('card-drawer');
  const content = document.getElementById('drawer-content');
  if (!backdrop || !drawer || !content) return;
  if (!state.board || !state.openCardId) {
    closeCardDrawer();
    return;
  }

  const cards = Array.isArray(state.board.cards) ? state.board.cards : [];
  const cardsById = new Map(cards.map((c) => [c.id, c]));
  const card = cardsById.get(state.openCardId);

  if (!card) {
    closeCardDrawer();
    return;
  }

  const colLabel = (state.board.columns || CANONICAL_COLUMNS).find((c) => c.id === card.column)?.label || card.column;
  const activeAgentHtml = card.agent
    ? `${renderVendorPill(card.agent.vendor, card.agent.role)} <span class="mono" style="font-size:11px; color:var(--text-muted);">${escapeHtml(card.agent.dispatch || '')}</span>`
    : '<span class="text-muted">None active</span>';

  const authorHtml = card.author_vendor ? renderVendorPill(card.author_vendor) : '<span class="mono">—</span>';
  const reviewerHtml = card.reviewer_vendor ? renderVendorPill(card.reviewer_vendor) : '<span class="mono">—</span>';

  const deps = Array.isArray(card.deps) ? card.deps : [];
  const depsHtml = deps.length
    ? deps.map((depId) => {
      const depCard = cardsById.get(depId);
      const isDone = depCard?.column === 'done';
      return `<button type="button" class="card-link-btn" data-open-card="${escapeHtml(depId)}" title="${escapeHtml(depCard?.title || depId)}">${isDone ? '&#10003; ' : ''}${escapeHtml(depId)}</button>`;
    }).join('')
    : '<span style="color:var(--text-muted); font-size:12px;">No upstream dependencies</span>';

  const children = Array.isArray(card.children) ? card.children : [];
  const childrenHtml = children.length
    ? children.map((cid) => {
      const cCard = cardsById.get(cid);
      return `<button type="button" class="card-link-btn" data-open-card="${escapeHtml(cid)}">${escapeHtml(cid)}${cCard ? ` (${escapeHtml(cCard.column)})` : ''}</button>`;
    }).join('')
    : '';

  const owns = Array.isArray(card.owns) ? card.owns : [];
  const ownsHtml = owns.length
    ? `<div class="code-chip-list">${owns.map((g) => `<span class="code-chip">${escapeHtml(g)}</span>`).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No file globs declared</span>';

  const dod = Array.isArray(card.dod) ? card.dod : [];
  const isCardDone = card.column === 'done';
  const dodHtml = dod.length
    ? `<div class="dod-list">${dod.map((item) => `
      <div class="dod-row">
        <span class="subtask-left">
          <span class="subtask-icon ${isCardDone ? 'is-done' : 'is-pending'}">${isCardDone ? '&#10003;' : '&bull;'}</span>
          <span>${escapeHtml(item)}</span>
        </span>
      </div>
    `).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No Definition of Done items</span>';

  const subtasks = Array.isArray(card.subtasks) ? card.subtasks : [];
  const subtasksDone = subtasks.filter((s) => s.status === 'done').length;
  const subtasksHtml = subtasks.length
    ? `<div class="subtask-list">${subtasks.map((st) => {
      const iconCls = statusClass(st.status);
      const glyph = st.status === 'done' ? '&#10003;' : st.status === 'in_progress' ? '&#9679;' : st.status === 'failed' ? '&#10005;' : '&cir;';
      return `
        <div class="subtask-row">
          <div class="subtask-left">
            <span class="subtask-icon ${iconCls}">${glyph}</span>
            <span class="mono" style="color:var(--text-secondary); font-size:11.5px;">${escapeHtml(st.id)}</span>
            <span>${escapeHtml(st.title)}</span>
          </div>
          <div style="display:flex; align-items:center; gap:6px;">
            ${st.orca_task_id ? `<span class="code-chip">${escapeHtml(st.orca_task_id)}</span>` : ''}
            <span class="status-badge ${iconCls}">${escapeHtml(formatStatusLabel(st.status))}</span>
          </div>
        </div>
      `;
    }).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No subtasks</span>';

  const cardEvents = (state.board.events || [])
    .filter((ev) => ev.card_id === card.id)
    .map((ev, idx) => ({ ev, idx, ms: Date.parse(ev.ts || '') || 0 }))
    .sort((a, c) => (c.ms - a.ms) || (c.idx - a.idx))
    .map((x) => x.ev);

  const cardEventsHtml = cardEvents.length
    ? `<div class="dod-list">${cardEvents.map((ev) => `
      <div class="subtask-row" style="flex-direction:column; align-items:flex-start; gap:5px;">
        <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; width:100%;">
          <span class="mono" style="font-size:11px; color:var(--text-muted);">${escapeHtml(formatTimestamp(ev.ts))}</span>
          ${ev.vendor ? renderVendorPill(ev.vendor, ev.role || '') : ''}
          ${ev.action ? `<span class="action-pill">${escapeHtml(ev.action)}</span>` : ''}
        </div>
        <div style="font-size:12.5px; color:var(--text-primary);">${formatBadgeTokens(escapeHtml(ev.message || ''))}</div>
      </div>
    `).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No events recorded for this card yet.</span>';

  const artifacts = Array.isArray(card.artifacts) ? card.artifacts : [];
  const artifactsHtml = artifacts.length
    ? `<div id="drawer-artifacts-list" class="code-chip-list">${artifacts.map((art) => `
      <button type="button" class="artifact-btn${state.drawerArtifactPath === art ? ' is-active' : ''}" data-drawer-artifact="${escapeHtml(art)}">&#128196; ${escapeHtml(art)}</button>
    `).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No artifacts attached</span>';

  const reqs = Array.isArray(card.reqs) ? card.reqs : [];
  const acs = Array.isArray(card.acs) ? card.acs : [];

  content.innerHTML = `
    <header class="drawer-header">
      <div style="min-width:0;">
        <div class="card-id-group">
          <span class="card-id" style="font-size:13px;">${escapeHtml(card.id)}</span>
          <span class="type-badge type-${escapeHtml(card.type || 'task')}">${escapeHtml(card.type || 'task')}</span>
          ${card.size ? `<span class="size-pill">Size ${escapeHtml(card.size)}</span>` : ''}
          <span class="status-badge">${escapeHtml(colLabel)}</span>
          ${card.orca_task_id ? `<span class="code-chip" title="Orca Task ID">${escapeHtml(card.orca_task_id)}${card.orca_status ? ` · ${escapeHtml(card.orca_status)}` : ''}</span>` : ''}
        </div>
        <h2 id="drawer-card-title" class="drawer-title">${escapeHtml(card.title)}</h2>
      </div>
      <button type="button" class="close-btn" id="btn-close-drawer" aria-label="Close card details">&times;</button>
    </header>

    <div class="drawer-body">
      <div class="meta-grid">
        <div class="meta-box">
          <span class="meta-box-label">Active / Last Agent</span>
          <div class="meta-box-val">${activeAgentHtml}</div>
        </div>
        <div class="meta-box">
          <span class="meta-box-label">Author &rarr; Reviewer</span>
          <div class="meta-box-val" style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
            ${authorHtml} <span>&rarr;</span> ${reviewerHtml}
            ${card.review_round ? `<span class="round-badge ${card.review_round > 1 ? 'is-multi' : ''}">R${escapeHtml(card.review_round)}</span>` : ''}
          </div>
        </div>
        <div class="meta-box">
          <span class="meta-box-label">Started / Updated</span>
          <div class="meta-box-val mono" style="font-size:11.5px;">
            Start: ${escapeHtml(formatTimestamp(card.started_at))}<br>
            Upd: ${escapeHtml(formatTimestamp(card.updated_at))}
          </div>
        </div>
        ${card.parent ? `
          <div class="meta-box">
            <span class="meta-box-label">Parent Epic</span>
            <div class="meta-box-val">
              <button type="button" class="card-link-btn" data-open-card="${escapeHtml(card.parent)}">${escapeHtml(card.parent)}</button>
            </div>
          </div>
        ` : ''}
      </div>

      ${childrenHtml ? `
        <div class="drawer-section">
          <div class="drawer-section-title">Child Tasks (${children.length})</div>
          <div class="code-chip-list">${childrenHtml}</div>
        </div>
      ` : ''}

      <div class="drawer-section">
        <div class="drawer-section-title">Requirements &amp; Acceptance Criteria</div>
        <div class="code-chip-list">
          ${reqs.length ? reqs.map(renderReqChip).join('') : '<span style="color:var(--text-muted); font-size:12px;">No REQs linked</span>'}
          ${acs.map((ac) => `<span class="code-chip">${escapeHtml(ac)}</span>`).join('')}
        </div>
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Dependencies (${deps.length})</div>
        <div class="code-chip-list">${depsHtml}</div>
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Owned Files (owns)</div>
        ${ownsHtml}
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Subtasks (${subtasksDone}/${subtasks.length})</div>
        ${subtasksHtml}
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Definition of Done</div>
        ${dodHtml}
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Artifacts (${artifacts.length}) — Click to Preview</div>
        ${artifactsHtml}
        <div id="drawer-artifact-reader"></div>
      </div>

      <div class="drawer-section">
        <div class="drawer-section-title">Card Timeline Events (${cardEvents.length})</div>
        ${cardEventsHtml}
      </div>
    </div>
  `;

  // Reveal only after content is ready (avoids empty shell if [hidden] is overridden by display:flex).
  backdrop.hidden = false;
  drawer.hidden = false;

  // If an artifact reader was already open during a live SSE refresh, restore it
  if (state.drawerArtifactPath && artifacts.includes(state.drawerArtifactPath)) {
    const cached = state.artifactCache.get(state.drawerArtifactPath);
    if (cached) {
      renderDrawerArtifactReader(state.drawerArtifactPath, { loading: false, ...cached });
    } else {
      selectDrawerArtifact(state.drawerArtifactPath);
    }
  }
}

/* ---------- Spec Requirement Modal ---------- */

function openReqModal(reqId) {
  pauseReplayIfPlaying();
  state.openReqId = reqId;
  renderReqModal();
}

function closeReqModal() {
  state.openReqId = null;
  const backdrop = document.getElementById('req-modal-backdrop');
  if (backdrop) backdrop.hidden = true;
}

function formatGwtText(raw) {
  const escaped = escapeHtml(raw);
  return escaped.replace(/\b(Given|When|Then|And)\b/g, '<span class="gwt-kw">$1</span>');
}

function renderReqModal() {
  const backdrop = document.getElementById('req-modal-backdrop');
  const content = document.getElementById('req-modal-content');
  if (!backdrop || !content || !state.board || !state.openReqId) return;

  const reqId = state.openReqId;
  const req = state.board.reqs?.[reqId];
  backdrop.hidden = false;

  if (!req) {
    const referencingCards = (state.board.cards || []).filter((c) => (c.reqs || []).includes(reqId));
    content.innerHTML = `
      <header class="modal-header">
        <div>
          <span class="card-id">${escapeHtml(reqId)}</span>
          <h2 id="req-modal-title" class="drawer-title">Requirement Details</h2>
        </div>
        <button type="button" class="close-btn" id="btn-close-req-modal" aria-label="Close requirement modal">&times;</button>
      </header>
      <div class="modal-body">
        <div class="empty-state">Requirement metadata for <strong>${escapeHtml(reqId)}</strong> has not been synced into <code>board.reqs</code> yet.</div>
        ${referencingCards.length ? `
          <div class="drawer-section">
            <div class="drawer-section-title">Referenced by Cards</div>
            <div class="code-chip-list">
              ${referencingCards.map((c) => `<button type="button" class="card-link-btn" data-open-card-from-modal="${escapeHtml(c.id)}">${escapeHtml(c.id)}: ${escapeHtml(c.title)}</button>`).join('')}
            </div>
          </div>
        ` : ''}
      </div>
    `;
    return;
  }

  const acs = Array.isArray(req.acs) ? req.acs : [];
  const tasks = Array.isArray(req.covered_by_tasks) ? req.covered_by_tasks : [];
  const tests = Array.isArray(req.covered_by_tests) ? req.covered_by_tests : [];

  const acsHtml = acs.length
    ? `<div class="ac-list">${acs.map((ac) => {
      if (typeof ac === 'string') {
        return `<div class="ac-item">${formatGwtText(ac)}</div>`;
      }
      return `<div class="ac-item"><span class="ac-id">${escapeHtml(ac.id || '')}</span>${formatGwtText(ac.text || '')}</div>`;
    }).join('')}</div>`
    : '<div style="color:var(--text-muted); font-size:12.5px;">No Acceptance Criteria listed.</div>';

  const tasksHtml = tasks.length
    ? `<div class="code-chip-list">${tasks.map((tid) => `<button type="button" class="card-link-btn" data-open-card-from-modal="${escapeHtml(tid)}">${escapeHtml(tid)}</button>`).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">Not covered by any task yet</span>';

  const testsHtml = tests.length
    ? `<div class="code-chip-list">${tests.map((t) => `<span class="code-chip">${escapeHtml(t)}</span>`).join('')}</div>`
    : '<span style="color:var(--text-muted); font-size:12px;">No linked test assertions yet</span>';

  content.innerHTML = `
    <header class="modal-header">
      <div style="min-width:0;">
        <div class="card-id-group">
          <span class="card-id" style="font-size:13px;">${escapeHtml(req.id || reqId)}</span>
          <span class="priority-badge priority-${escapeHtml(req.priority || 'SHOULD')}">[${escapeHtml(req.priority || 'SHOULD')}]</span>
          <span class="status-badge ${statusClass(req.status)}">${escapeHtml(formatStatusLabel(req.status))}</span>
        </div>
        <h2 id="req-modal-title" class="drawer-title">${escapeHtml(req.title || reqId)}</h2>
      </div>
      <button type="button" class="close-btn" id="btn-close-req-modal" aria-label="Close requirement modal">&times;</button>
    </header>

    <div class="modal-body">
      ${req.description ? `
        <div class="drawer-section">
          <div class="drawer-section-title">Specification Description</div>
          <div style="font-size:13.5px; color:var(--text-secondary); line-height:1.55;">${escapeHtml(req.description)}</div>
        </div>
      ` : ''}

      <div class="drawer-section">
        <div class="drawer-section-title">Acceptance Criteria (Given / When / Then) — ${acs.length}</div>
        ${acsHtml}
      </div>

      <div class="meta-grid">
        <div class="meta-box">
          <span class="meta-box-label">Covered by Tasks (${tasks.length})</span>
          <div class="meta-box-val">${tasksHtml}</div>
        </div>
        <div class="meta-box">
          <span class="meta-box-label">Covered by Tests (${tests.length})</span>
          <div class="meta-box-val">${testsHtml}</div>
        </div>
      </div>
    </div>
  `;
}

/* ---------- Standalone Artifact Preview Modal ---------- */

async function openArtifactModal(relpath) {
  pauseReplayIfPlaying();
  state.openArtifactPath = relpath;
  renderArtifactModal({ loading: true });
  const result = await fetchArtifactContent(relpath);
  if (state.openArtifactPath === relpath) {
    renderArtifactModal({ loading: false, ...result });
  }
}

function closeArtifactModal() {
  state.openArtifactPath = null;
  const backdrop = document.getElementById('artifact-modal-backdrop');
  if (backdrop) backdrop.hidden = true;
}

function renderArtifactModal(overridePayload = null) {
  const backdrop = document.getElementById('artifact-modal-backdrop');
  const content = document.getElementById('artifact-modal-content');
  if (!backdrop || !content || !state.openArtifactPath) return;

  backdrop.hidden = false;
  const relpath = state.openArtifactPath;
  const cached = overridePayload || state.artifactCache.get(relpath);

  let bodyHtml = '';
  if (!cached || cached.loading) {
    bodyHtml = '<div class="empty-state">Loading artifact Markdown&hellip;</div>';
    if (!cached) {
      fetchArtifactContent(relpath).then((res) => {
        if (state.openArtifactPath === relpath) {
          renderArtifactModal({ loading: false, ...res });
        }
      });
    }
  } else if (cached.error) {
    bodyHtml = `<div class="empty-state">${escapeHtml(cached.error)}</div>`;
  } else {
    bodyHtml = `<div class="md-body">${renderMarkdown(cached.content)}</div>`;
  }

  content.innerHTML = `
    <header class="modal-header">
      <div style="min-width:0;">
        <div class="drawer-section-title">SDD Artifact Reader</div>
        <h2 id="artifact-modal-title" class="drawer-title mono" style="font-size:14.5px; color:#93c5fd;">${escapeHtml(relpath)}</h2>
      </div>
      <button type="button" class="close-btn" id="btn-close-artifact-modal" aria-label="Close artifact modal">&times;</button>
    </header>
    <div class="modal-body">
      ${bodyHtml}
    </div>
  `;
}

/* ---------- Navigation & Event Wiring ---------- */

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  document.querySelectorAll('.view-panel').forEach((panel) => {
    const active = panel.id === `view-${tabName}`;
    panel.classList.toggle('is-active', active);
    panel.hidden = !active;
  });
  renderActiveView();
}

function resetBoardFilters() {
  state.filters.search = '';
  state.filters.vendor = 'all';
  state.filters.type = 'all';
  state.filters.epic = 'all';
  state.filters.showEpics = true;

  const searchInput = document.getElementById('filter-search');
  const typeSel = document.getElementById('filter-type');
  const epicSel = document.getElementById('filter-epic');
  const showEpicsChk = document.getElementById('filter-show-epics');

  if (searchInput) searchInput.value = '';
  if (typeSel) typeSel.value = 'all';
  if (epicSel) epicSel.value = 'all';
  if (showEpicsChk) showEpicsChk.checked = true;

  document.querySelectorAll('[data-vendor-filter]').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.vendorFilter === 'all');
  });

  renderKanbanBoard();
}

function bindEvents() {
  let flowResizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(flowResizeTimer);
    flowResizeTimer = setTimeout(() => {
      if (state.activeTab === 'pipeline') drawPipelineEdges();
      if (state.activeTab === 'board' && state.boardLayout === 'flow') {
        const phase = state.flowPhaseId
          ? SDD_FLOW_PHASES.nodes.find((p) => p.id === state.flowPhaseId)
          : null;
        const edges = phase
          ? SDD_FLOW_GRAPH.edges.filter((e) => phase.stages.includes(e.from) && phase.stages.includes(e.to))
          : SDD_FLOW_PHASES.edges;
        drawFlowEdges('board-flow-graph', 'board-flow-edges', edges);
      }
    }, 80);
  });

  document.querySelectorAll('[data-board-layout]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.boardLayout = btn.dataset.boardLayout === 'columns' ? 'columns' : 'flow';
      if (state.boardLayout === 'columns') state.flowPhaseId = null;
      renderKanbanBoard();
    });
  });

  // Header refresh & replay toggle
  document.getElementById('btn-refresh')?.addEventListener('click', () => {
    loadInitialBoard(true);
  });

  document.getElementById('btn-replay-toggle')?.addEventListener('click', () => {
    if (state.replay.active) exitReplayMode();
    else enterReplayMode();
  });

  // Replay Control Bar bindings
  document.getElementById('btn-replay-play')?.addEventListener('click', toggleReplayPlay);
  document.getElementById('btn-replay-reset')?.addEventListener('click', () => setReplayStep(0));
  document.getElementById('btn-replay-prev')?.addEventListener('click', () => {
    setReplayStep(state.replay.stepIndex - 1);
  });
  document.getElementById('btn-replay-next')?.addEventListener('click', () => {
    setReplayStep(state.replay.stepIndex + 1);
  });
  document.getElementById('btn-replay-exit')?.addEventListener('click', exitReplayMode);

  document.querySelectorAll('.replay-speed-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.replay.speed = Number(btn.dataset.replaySpeed) || 1;
      renderReplayBar();
      if (state.replay.active && state.replay.isPlaying) {
        scheduleNextReplayTick();
      }
    });
  });

  document.getElementById('replay-scrubber')?.addEventListener('input', (e) => {
    setReplayStep(Number(e.target.value));
  });

  // View tabs
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  // Kanban filters
  document.getElementById('filter-search')?.addEventListener('input', (e) => {
    state.filters.search = e.target.value;
    renderKanbanBoard();
  });

  document.querySelectorAll('[data-vendor-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.filters.vendor = btn.dataset.vendorFilter;
      document.querySelectorAll('[data-vendor-filter]').forEach((b) => {
        b.classList.toggle('is-active', b === btn);
      });
      renderKanbanBoard();
    });
  });

  document.getElementById('filter-type')?.addEventListener('change', (e) => {
    state.filters.type = e.target.value;
    renderKanbanBoard();
  });

  document.getElementById('filter-epic')?.addEventListener('change', (e) => {
    state.filters.epic = e.target.value;
    renderKanbanBoard();
  });

  document.getElementById('filter-show-epics')?.addEventListener('change', (e) => {
    state.filters.showEpics = e.target.checked;
    renderKanbanBoard();
  });

  document.getElementById('btn-reset-filters')?.addEventListener('click', resetBoardFilters);

  // Timeline filters
  document.getElementById('timeline-search')?.addEventListener('input', (e) => {
    state.filters.timelineSearch = e.target.value;
    renderTimelineView();
  });
  document.getElementById('timeline-stage')?.addEventListener('change', (e) => {
    state.filters.timelineStage = e.target.value;
    renderTimelineView();
  });
  document.getElementById('timeline-vendor')?.addEventListener('change', (e) => {
    state.filters.timelineVendor = e.target.value;
    renderTimelineView();
  });

  // Global delegated click handling for REQ chips, card links, artifact buttons, and modal closes
  document.addEventListener('click', (e) => {
    const reqTrigger = e.target.closest('[data-req-id]');
    if (reqTrigger) {
      e.stopPropagation();
      openReqModal(reqTrigger.dataset.reqId);
      return;
    }

    const modalCardTrigger = e.target.closest('[data-open-card-from-modal]');
    if (modalCardTrigger) {
      e.stopPropagation();
      closeReqModal();
      openCardDrawer(modalCardTrigger.dataset.openCardFromModal);
      return;
    }

    const openCardTrigger = e.target.closest('[data-open-card]');
    if (openCardTrigger) {
      e.stopPropagation();
      openCardDrawer(openCardTrigger.dataset.openCard);
      return;
    }

    const drawerArtTrigger = e.target.closest('[data-drawer-artifact]');
    if (drawerArtTrigger) {
      e.stopPropagation();
      selectDrawerArtifact(drawerArtTrigger.dataset.drawerArtifact);
      return;
    }

    const modalArtTrigger = e.target.closest('[data-artifact-modal]');
    if (modalArtTrigger) {
      e.stopPropagation();
      openArtifactModal(modalArtTrigger.dataset.artifactModal);
      return;
    }

    if (e.target.closest('#btn-close-drawer-artifact')) {
      state.drawerArtifactPath = null;
      renderDrawerArtifactReader(null, {});
      return;
    }

    if (e.target.closest('#btn-close-drawer') || e.target.id === 'drawer-backdrop') {
      closeCardDrawer();
      return;
    }

    if (e.target.closest('#btn-close-req-modal') || e.target.id === 'req-modal-backdrop') {
      closeReqModal();
      return;
    }

    if (e.target.closest('#btn-close-artifact-modal') || e.target.id === 'artifact-modal-backdrop') {
      closeArtifactModal();
      return;
    }

    if (e.target.closest('[data-flow-back]')) {
      openFlowPhase(null);
      return;
    }

    const cardEl = e.target.closest('.card[data-card-id], .flow-card[data-card-id]');
    if (cardEl) {
      openCardDrawer(cardEl.dataset.cardId);
      return;
    }

    const phaseEl = e.target.closest('[data-open-phase]');
    if (phaseEl?.dataset.openPhase) {
      openFlowPhase(phaseEl.dataset.openPhase);
    }
  });

  // Keyboard support (Enter on card, Escape to close overlays, / to search)
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (state.openReqId) {
        closeReqModal();
      } else if (state.openArtifactPath) {
        closeArtifactModal();
      } else if (state.openCardId) {
        closeCardDrawer();
      } else if (state.flowPhaseId && state.activeTab === 'board' && state.boardLayout === 'flow') {
        openFlowPhase(null);
      }
      return;
    }

    if (
      e.key === 'Enter'
      && e.target.dataset?.cardId
      && (e.target.classList?.contains('card') || e.target.classList?.contains('flow-card'))
    ) {
      openCardDrawer(e.target.dataset.cardId);
      return;
    }

    if (e.key === 'Enter' && e.target.dataset?.openPhase) {
      openFlowPhase(e.target.dataset.openPhase);
      return;
    }

    if (
      e.key === '/' &&
      state.activeTab === 'board' &&
      !state.openCardId &&
      !state.openReqId &&
      !state.openArtifactPath &&
      !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)
    ) {
      e.preventDefault();
      document.getElementById('filter-search')?.focus();
      return;
    }

    if (
      state.replay.active &&
      !state.openCardId &&
      !state.openReqId &&
      !state.openArtifactPath &&
      !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)
    ) {
      if (e.key === ' ') {
        e.preventDefault();
        toggleReplayPlay();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setReplayStep(state.replay.stepIndex - 1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setReplayStep(state.replay.stepIndex + 1);
      }
    }
  });
}

function init() {
  bindEvents();
  loadInitialBoard(false);
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
}

export { buildBoardAtReplayStep };
