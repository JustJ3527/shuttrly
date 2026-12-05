/* =============================================== */
/* =   GALLERY (photos/gallery.html)              = */
/* =   Filters auto-submit + select mode with     = */
/* =   bulk actions (collection, privacy, delete) = */
/* =============================================== */

(function () {
    const page = document.getElementById('gallery-page');
    if (!page) return;

    const filters = document.getElementById('gallery-filters');
    const grid = document.getElementById('gallery-grid');
    const toggleBtn = document.getElementById('gallery-select-toggle');
    const bar = document.getElementById('gallery-selection-bar');
    const countEl = document.getElementById('gallery-selected-count');
    const selected = new Set();

    // ----- Filters: selects submit on change, search on Enter -----
    if (filters) {
        filters.querySelectorAll('select').forEach((select) => {
            select.addEventListener('change', () => filters.submit());
        });
    }

    if (!grid) return;

    // ----- Helpers -----
    function csrfToken() {
        const input = document.querySelector('[name=csrfmiddlewaretoken]');
        if (input) return input.value;
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function notify(title, message, type) {
        if (typeof window.showToast === 'function') window.showToast(title, message, type);
    }

    async function postJSON(url, data) {
        const response = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
            credentials: 'same-origin',
            body: JSON.stringify(data),
        });
        return response.json();
    }

    // ----- Select mode -----
    function setSelecting(on) {
        page.classList.toggle('is-selecting', on);
        if (toggleBtn) {
            toggleBtn.classList.toggle('active', on);
            toggleBtn.innerHTML = on
                ? '<i class="fas fa-times"></i> Done'
                : '<i class="far fa-check-circle"></i> Select';
        }
        if (!on) {
            selected.clear();
            grid.querySelectorAll('.gallery-item.is-selected').forEach((el) => el.classList.remove('is-selected'));
        }
        updateBar();
    }

    function updateBar() {
        const selecting = page.classList.contains('is-selecting');
        bar.hidden = !selecting;
        countEl.textContent = selected.size;
        bar.querySelectorAll('[data-gallery-action]').forEach((btn) => {
            if (btn.dataset.galleryAction !== 'cancel') btn.disabled = selected.size === 0;
        });
    }

    if (toggleBtn) {
        toggleBtn.addEventListener('click', () => setSelecting(!page.classList.contains('is-selecting')));
    }

    grid.addEventListener('click', (event) => {
        if (!page.classList.contains('is-selecting')) return; // normal click opens the photo
        const item = event.target.closest('.gallery-item');
        if (!item) return;
        event.preventDefault();
        const id = item.dataset.photoId;
        if (selected.has(id)) {
            selected.delete(id);
            item.classList.remove('is-selected');
        } else {
            selected.add(id);
            item.classList.add('is-selected');
        }
        updateBar();
    });

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && page.classList.contains('is-selecting')) setSelecting(false);
    });

    // ----- Bulk actions -----
    const ids = () => Array.from(selected).join(',');

    async function bulk(data, successMessage) {
        try {
            const result = await postJSON('/photos/advanced-bulk-actions/', Object.assign({ photo_ids: ids() }, data));
            if (result.success) {
                notify('Done', result.message || successMessage, 'success');
                window.location.reload();
            } else {
                notify('Error', result.message || 'Something went wrong', 'error');
            }
        } catch (err) {
            notify('Error', 'Network error, please try again', 'error');
        }
    }

    const modalEl = document.getElementById('gallery-collection-modal');

    bar.addEventListener('click', async (event) => {
        const btn = event.target.closest('[data-gallery-action]');
        if (!btn) return;
        const action = btn.dataset.galleryAction;

        if (action === 'cancel') return setSelecting(false);
        if (selected.size === 0) return;

        if (action === 'delete') {
            const n = selected.size;
            if (!window.confirm(`Delete ${n} photo${n > 1 ? 's' : ''}? This cannot be undone.`)) return;
            return bulk({ action: 'delete' }, 'Photos deleted');
        }
        if (action === 'private' || action === 'public') {
            return bulk({ action: 'bulk_edit', is_private: action === 'private' ? 'true' : 'false' }, 'Privacy updated');
        }
        if (action === 'collection' && modalEl && window.bootstrap) {
            bootstrap.Modal.getOrCreateInstance(modalEl).show();
        }
    });

    const confirmBtn = document.getElementById('gallery-collection-confirm');
    if (confirmBtn) {
        confirmBtn.addEventListener('click', async () => {
            const select = document.getElementById('gallery-collection-select');
            const newName = document.getElementById('gallery-collection-new').value.trim();
            const collectionId = select ? select.value : '';
            if (!collectionId && !newName) {
                notify('Add to collection', 'Choose a collection or type a name', 'info');
                return;
            }
            confirmBtn.disabled = true;
            try {
                const result = await postJSON('/photos/add-to-collection/', {
                    photo_ids: ids(),
                    collection_id: newName ? '' : collectionId,
                    new_collection_name: newName,
                });
                if (result.success) {
                    bootstrap.Modal.getOrCreateInstance(modalEl).hide();
                    notify('Added', result.message || 'Photos added to the collection', 'success');
                    setSelecting(false);
                } else {
                    notify('Error', result.message || 'Could not add the photos', 'error');
                }
            } catch (err) {
                notify('Error', 'Network error, please try again', 'error');
            } finally {
                confirmBtn.disabled = false;
            }
        });
    }
})();
