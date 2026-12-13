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

function powerShellLiteral(value) {
  return "'" + value.replace(/['\u2018-\u201b]/g, "'$&") + "'";
}

function normalizeSlug(raw) {
  return String(raw || '')
    .trim()
    .toLowerCase()
    .replace(/[_\s]+/g, '-')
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
    const card = document.createElement('div');
    card.className = 'hub-project-card';
    card.setAttribute('role', 'listitem');
    const link = document.createElement('a');
    link.href = project.board_url || `/p/${encodeURIComponent(project.slug)}/`;
    link.innerHTML = `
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
    card.appendChild(link);
    if (project.has_sdd && /^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(project.slug)) {
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.className = 'btn-ghost';
      copy.textContent = 'Copy Coordinator prompt';
      copy.addEventListener('click', async () => {
        const prompt = [
          `Act as Factory Farm Coordinator. Read AGENTS.md and factory/roles/coordinator.md in ${data.factory_dir} (read-only tooling).`,
          `Continue only the existing project "${project.slug}" at ${project.path}.`,
          `$env:FACTORY_PROJECT_DIR = ${powerShellLiteral(project.path)}`,
          `$factoryRoot = ${powerShellLiteral(data.factory_dir)}`,
          'Set-Location -LiteralPath $env:FACTORY_PROJECT_DIR -ErrorAction Stop',
          `uv run --project $factoryRoot factory resume ${project.slug}`,
          'Verify the returned project and directory. Keep this working directory and use uv run --project $factoryRoot factory for every Factory command.',
          'Keep all documentation, tasks, reviews and reports under .sdd/, message files under .sdd/messages/ and scratch files under .factory/tmp/ in the product.',
          `Use uv run --project $factoryRoot factory dispatch ${project.slug} --role <role> --live for stage workers. Add --task <task_id> for developers and code reviewers. Let Factory select a verified provider. If no eligible account is available, stop and report it.`,
          'At Grill-me, including on resume, show all open questions in one chat table. Keep context and the bold question together in one cell before the recommendation. Follow the Coordinator playbook.',
          'Continue from the saved stage. Reuse its Orca run or bind the first run with Factory if none exists. Stop and ask me if the project is missing or the run conflicts. Never initialize another project.',
        ].join('\n');
        try {
          await navigator.clipboard.writeText(prompt);
          copy.textContent = 'Copied';
          setTimeout(() => { copy.textContent = 'Copy Coordinator prompt'; }, 2000);
        } catch {
          window.prompt('Copy the Coordinator prompt', prompt);
        }
      });
      card.appendChild(copy);
    }
    list.appendChild(card);
  }
}

function wireForm() {
  const form = document.getElementById('create-form');
  const slugInput = document.getElementById('field-slug');
  const titleInput = document.getElementById('field-title');
  const err = document.getElementById('create-error');
  const submit = document.getElementById('btn-create');

  function validateSlug() {
    const slug = normalizeSlug(slugInput.value);
    const valid = /^[a-z][a-z0-9-]{0,62}$/.test(slug)
      && !/^(slug|con|prn|aux|nul|com[1-9]|lpt[1-9])$/.test(slug);
    slugInput.setCustomValidity(valid ? '' : 'Choose a unique name like coffee-time (up to 63 characters).');
    return valid;
  }
  slugInput.addEventListener('input', validateSlug);
  slugInput.addEventListener('blur', () => {
    slugInput.value = normalizeSlug(slugInput.value);
    if (!validateSlug()) slugInput.reportValidity();
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    err.hidden = true;
    err.textContent = '';
    const slug = normalizeSlug(slugInput.value);
    if (!validateSlug()) {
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
