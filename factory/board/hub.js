/**
 * Factory Farm launcher hub — list / create projects, open Kanban boards.
 */

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function normalizeSlug(raw) {
  return String(raw || '')
    .trim()
    .toLowerCase()
    .replace(/[_\s]+/g, '-')
    .replace(/[^a-z0-9-]/g, '')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '');
}

async function loadProjects() {
  const list = document.getElementById('projects-list');
  const empty = document.getElementById('projects-empty');
  const meta = document.getElementById('projects-meta');
  meta.textContent = 'Loading…';
  const res = await fetch('/api/projects', { cache: 'no-store' });
  if (!res.ok) {
    meta.textContent = `Failed to load projects (${res.status})`;
    return;
  }
  const data = await res.json();
  const projects = Array.isArray(data.projects) ? data.projects : [];
  meta.textContent = `${projects.length} project${projects.length === 1 ? '' : 's'} · ${data.projects_dir || 'projects/'}`;
  list.innerHTML = '';
  empty.hidden = projects.length > 0;
  for (const project of projects) {
    const card = document.createElement('a');
    card.href = project.board_url || `/p/${encodeURIComponent(project.slug)}/`;
    card.className = 'hub-project-card';
    card.setAttribute('role', 'listitem');
    card.innerHTML = `
      <div class="hub-project-top">
        <span class="hub-project-slug">${escapeHtml(project.slug)}</span>
        ${project.stage ? `<span class="status-badge">${escapeHtml(project.stage)}</span>` : ''}
      </div>
      <div class="hub-project-title">${escapeHtml(project.title || project.slug)}</div>
      <div class="hub-project-foot">
        <span>${project.has_sdd ? 'SDD ready' : 'No .sdd yet'}</span>
        <span>${project.updated_at ? escapeHtml(String(project.updated_at).replace('T', ' ').replace('Z', ' UTC')) : ''}</span>
      </div>
    `;
    list.appendChild(card);
  }
}

function wireForm() {
  const form = document.getElementById('create-form');
  const slugInput = document.getElementById('field-slug');
  const titleInput = document.getElementById('field-title');
  const err = document.getElementById('create-error');
  const submit = document.getElementById('btn-create');

  slugInput.addEventListener('blur', () => {
    const normalized = normalizeSlug(slugInput.value);
    if (normalized) slugInput.value = normalized;
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    err.hidden = true;
    err.textContent = '';
    const slug = normalizeSlug(slugInput.value);
    if (!/^[a-z][a-z0-9-]{0,62}$/.test(slug)) {
      err.textContent = 'Use a kebab-case slug like coffee-time.';
      err.hidden = false;
      return;
    }
    submit.disabled = true;
    submit.textContent = 'Creating…';
    try {
      const res = await fetch('/api/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          slug,
          title: titleInput.value.trim() || undefined,
          private: document.getElementById('field-visibility').value
            ? document.getElementById('field-visibility').value === 'private' : undefined,
          no_remote: document.getElementById('field-no-remote').checked || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || `Create failed (${res.status})`);
      }
      window.location.href = data.board_url || `/p/${encodeURIComponent(slug)}/`;
    } catch (error) {
      err.textContent = error?.message || String(error);
      err.hidden = false;
      submit.disabled = false;
      submit.textContent = 'Create & open board';
    }
  });
}

document.getElementById('btn-refresh-projects')?.addEventListener('click', () => {
  loadProjects().catch((error) => {
    document.getElementById('projects-meta').textContent = error?.message || String(error);
  });
});

wireForm();
loadProjects().catch((error) => {
  document.getElementById('projects-meta').textContent = error?.message || String(error);
});
