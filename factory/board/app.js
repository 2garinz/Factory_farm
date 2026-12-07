/**
 * Factory Farm — SDD Kanban & Observability UI
 * Zero-build vanilla ES Module. Supports live SSE mode (/api/board, /api/stream, /api/artifact),
 * standalone offline snapshot export (window.__FACTORY_SNAPSHOT__), and static sample fallback.
 */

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
  board: null,
  mode: 'loading', // 'live' | 'reconnecting' | 'snapshot' | 'sample' | 'error'
  errorMessage: null,
  activeTab: 'board', // 'board' | 'pipeline' | 'timeline' | 'metrics'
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
  openCardId: null,
  drawerArtifactPath: null,
  openReqId: null,
  openArtifactPath: null,
  artifactCache: new Map(),
  eventSource: null,
};

/* ---------- Utilities & Escaping ---------- */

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

function lookupSnapshotArtifact(relpath) {
  const snap = window.__FACTORY_SNAPSHOT__;
  if (!snap || !snap.artifacts) return null;
  if (Object.prototype.hasOwnProperty.call(snap.artifacts, relpath)) {
    return snap.artifacts[relpath];
  }
  const normalized = String(relpath).replace(/^\.\//, '').replace(/^\/+/, '');
  for (const [k, v] of Object.entries(snap.artifacts)) {
    if (k.replace(/^\.\//, '').replace(/^\/+/, '') === normalized) {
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
    const res = await fetch(`/api/artifact?path=${encodeURIComponent(relpath)}`, { cache: 'no-store' });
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
      const sampleContent = SAMPLE_ARTIFACTS[relpath] ?? SAMPLE_ARTIFACTS[normalized];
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
    const es = new EventSource('/api/stream');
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
      const apiRes = await fetch('/api/board', { cache: 'no-store' });
      if (!apiRes.ok) throw new Error(`HTTP ${apiRes.status}`);
      const boardJson = await apiRes.json();
      if (!boardJson || typeof boardJson !== 'object' || !Array.isArray(boardJson.cards)) {
        throw new Error('Invalid /api/board payload');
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

/* ---------- Render Pipeline ---------- */

function applyBoardData(board) {
  state.board = board;
  renderHeader();
  renderConnectionStatus();
  renderGlobalBanner();
  syncFilterOptions();
  renderActiveView();
  if (state.openCardId) renderCardDrawer();
  if (state.openReqId) renderReqModal();
  if (state.openArtifactPath) renderArtifactModal();
}

function renderConnectionStatus() {
  const pill = document.getElementById('connection-status');
  const label = document.getElementById('connection-label');
  if (!pill || !label) return;

  pill.className = 'status-pill';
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
    <article class="card ${typeCls}${selectedCls}" data-card-id="${escapeHtml(card.id)}" tabindex="0">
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

function renderKanbanBoard() {
  const b = state.board;
  const container = document.getElementById('kanban-columns');
  if (!b || !container) return;

  // Preserve scroll positions across live updates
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

  // Update filter summary & reset button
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

  // Restore scroll positions
  container.scrollLeft = prevScrollLeft;
  container.querySelectorAll('.column-body[data-col-id]').forEach((el) => {
    const savedTop = prevColScrolls.get(el.dataset.colId);
    if (savedTop) el.scrollTop = savedTop;
  });
}

/* ---------- View 2: SDD Pipeline (0-9) ---------- */

function renderPipelineView() {
  const b = state.board;
  const root = document.getElementById('pipeline-content');
  if (!b || !root) return;

  const stages = [...(Array.isArray(b.stages) ? b.stages : [])].sort((a, c) => (a.index ?? 0) - (c.index ?? 0));
  const gates = Array.isArray(b.gates) ? b.gates : [];
  const doneCount = stages.filter((s) => s.status === 'done').length;
  const pct = stages.length ? Math.round((doneCount / stages.length) * 100) : 0;

  const stageCardsHtml = stages.map((st) => {
    const isCurrent = st.id === b.current_stage || String(st.index) === String(b.current_stage);
    const cls = `status-${escapeHtml(st.status || 'pending')}${isCurrent ? ' is-current' : ''}`;
    const loopsBadge = st.loops && st.loops > 0
      ? `<span class="loop-pill">${escapeHtml(st.loops)} loop${st.loops > 1 ? 's' : ''}</span>`
      : '';
    const artifactBtn = st.artifact
      ? `<button type="button" class="artifact-btn" data-artifact-modal="${escapeHtml(st.artifact)}" title="Preview ${escapeHtml(st.artifact)}">&#128196; ${escapeHtml(st.artifact)}</button>`
      : `<span class="stage-times">No stage artifact yet</span>`;

    return `
      <article class="stage-card ${cls}">
        <div class="stage-top">
          <div>
            <div class="stage-id">${escapeHtml(st.id || `stage-${st.index}`)}</div>
            <div class="stage-label">${escapeHtml(st.label || st.id)}</div>
          </div>
          <span class="status-badge ${statusClass(st.status)}">${escapeHtml(formatStatusLabel(st.status))}</span>
        </div>

        <div class="stage-stats">
          <span>&#9201; ${escapeHtml(formatDuration(st.duration_sec))}</span>
          ${loopsBadge}
        </div>

        <div class="stage-times">
          ${st.started_at ? `Started: <span class="mono">${escapeHtml(formatTimestamp(st.started_at))}</span>` : 'Not started'}
          ${st.completed_at ? `<br>Done: <span class="mono">${escapeHtml(formatTimestamp(st.completed_at))}</span>` : ''}
        </div>

        ${artifactBtn}
      </article>
    `;
  }).join('');

  const gatesHtml = gates.length
    ? gates.map((g) => `
      <article class="gate-card status-${escapeHtml(g.status || 'pending')}">
        <div class="gate-top">
          <span class="gate-id">${escapeHtml(g.id)}</span>
          <span class="status-badge ${statusClass(g.status)}">${escapeHtml(formatStatusLabel(g.status))}</span>
        </div>
        <div class="gate-title">${escapeHtml(g.title || g.id)}</div>
        <div class="gate-meta">
          Stage: ${escapeHtml(g.stage || '—')}
          ${g.decided_at ? ` &middot; Decided ${escapeHtml(formatTimestamp(g.decided_at))}` : ' &middot; Awaiting decision'}
        </div>
        ${g.note ? `<div class="gate-note">${escapeHtml(g.note)}</div>` : ''}
      </article>
    `).join('')
    : `<div class="empty-state">No gates configured for this run.</div>`;

  root.innerHTML = `
    <div class="pipeline-header-card">
      <div class="pipeline-progress-wrap">
        <div class="pipeline-progress-title">
          <span>SDD Pipeline Progress (Stages 00&ndash;09)</span>
          <span class="mono">${doneCount} / ${stages.length} stages complete (${pct}%)</span>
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

    <h3 class="section-heading">Pipeline Stages (00 Intake &rarr; 09 Report)</h3>
    <div class="pipeline-flow">
      ${stageCardsHtml || '<div class="empty-state">No stages reported.</div>'}
    </div>

    <h3 class="section-heading">Autonomy &amp; Human Approval Gates</h3>
    <div class="gates-grid">
      ${gatesHtml}
    </div>
  `;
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
  const estCost = Number(m.estimated_cost_usd || 0);
  const totalDur = Number(m.total_duration_sec || 0);

  // Vendor activity bars
  const va = m.vendor_activity || {};
  const claudeCount = Number(va.claude || 0);
  const codexCount = Number(va.codex || 0);
  const geminiCount = Number(va.antigravity || 0);
  const vaSum = claudeCount + codexCount + geminiCount;

  const vendorRows = [
    { key: 'claude', label: 'Anthropic Claude', count: claudeCount, cls: 'vendor-claude' },
    { key: 'codex', label: 'OpenAI Codex / GPT', count: codexCount, cls: 'vendor-codex' },
    { key: 'antigravity', label: 'Google Gemini', count: geminiCount, cls: 'vendor-antigravity' },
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
    : `<tr><td colspan="5">No active Orca workers reported.</td></tr>`;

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
        <span class="kpi-value">$${estCost.toFixed(2)}</span>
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
  state.openCardId = cardId;
  state.drawerArtifactPath = null;
  renderCardDrawer();
  // Highlight selected card on board without full layout jump
  if (state.activeTab === 'board') {
    document.querySelectorAll('.card.is-selected').forEach((el) => el.classList.remove('is-selected'));
    const cardEl = document.querySelector(`.card[data-card-id="${CSS.escape(cardId)}"]`);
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
  if (!backdrop || !drawer || !content || !state.board || !state.openCardId) return;

  const cards = Array.isArray(state.board.cards) ? state.board.cards : [];
  const cardsById = new Map(cards.map((c) => [c.id, c]));
  const card = cardsById.get(state.openCardId);

  if (!card) {
    closeCardDrawer();
    return;
  }

  backdrop.hidden = false;
  drawer.hidden = false;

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
  // Header refresh
  document.getElementById('btn-refresh')?.addEventListener('click', () => {
    loadInitialBoard(true);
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

    const cardEl = e.target.closest('.card[data-card-id]');
    if (cardEl) {
      openCardDrawer(cardEl.dataset.cardId);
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
      }
      return;
    }

    if (e.key === 'Enter' && e.target.classList?.contains('card') && e.target.dataset.cardId) {
      openCardDrawer(e.target.dataset.cardId);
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
    }
  });
}

function init() {
  bindEvents();
  loadInitialBoard(false);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
