/* ===================================================================
   Local File Transfer — Frontend Application
   Upload engine, file browser, settings, progress tracking
   =================================================================== */

(function () {
    'use strict';

    // ---------------------------------------------------------------
    // Configuration
    // ---------------------------------------------------------------
    let CONCURRENT_UPLOADS = 3;
    let PIN_HEADER = '';

    // ---------------------------------------------------------------
    // State
    // ---------------------------------------------------------------
    const state = {
        currentPage: 'upload',
        // Upload
        uploadQueue: [],       // Array of { file, status, progress, error, xhr, id }
        uploading: false,
        activeUploads: 0,
        completedCount: 0,
        failedCount: 0,
        totalBytes: 0,
        uploadedBytes: 0,
        uploadStartTime: 0,
        // Files browser
        currentPath: '',
        fileItems: [],
        selectedFiles: new Set(),
        sortKey: 'name',
        sortDir: 'asc',
    };

    let nextUploadId = 0;

    // ---------------------------------------------------------------
    // Utility helpers
    // ---------------------------------------------------------------
    function $(sel) { return document.querySelector(sel); }
    function $$(sel) { return document.querySelectorAll(sel); }

    function formatSize(bytes) {
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
        return (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
    }

    function formatSpeed(bytesPerSec) {
        if (bytesPerSec < 1024) return bytesPerSec.toFixed(0) + ' B/s';
        if (bytesPerSec < 1024 * 1024) return (bytesPerSec / 1024).toFixed(1) + ' KB/s';
        return (bytesPerSec / (1024 * 1024)).toFixed(1) + ' MB/s';
    }

    function fileTypeIcon(type, name) {
        if (type === 'folder') return '📁';
        const ext = (name || '').split('.').pop().toLowerCase();
        const imageExts = ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'heic', 'heif', 'tiff', 'tif', 'svg'];
        const videoExts = ['mov', 'mp4', 'avi', 'mkv', 'wmv', 'm4v', '3gp', 'webm'];
        if (imageExts.includes(ext)) return '🖼️';
        if (videoExts.includes(ext)) return '🎥';
        if (ext === 'pdf') return '📄';
        if (['zip', 'rar', '7z'].includes(ext)) return '📦';
        if (['doc', 'docx', 'txt', 'rtf'].includes(ext)) return '📝';
        return '📎';
    }

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    function apiHeaders() {
        const h = { 'Accept': 'application/json' };
        if (PIN_HEADER) h['X-Pin'] = PIN_HEADER;
        return h;
    }

    async function apiFetch(url, options = {}) {
        const headers = { ...apiHeaders(), ...(options.headers || {}) };
        const resp = await fetch(url, { ...options, headers });
        if (resp.status === 401) {
            const data = await resp.json().catch(() => ({}));
            if (data.pin_required) {
                showPinModal();
                throw new Error('PIN required');
            }
        }
        return resp;
    }

    // ---------------------------------------------------------------
    // Connection status
    // ---------------------------------------------------------------
    const PING_TIMEOUT = 4000;
    let pingTimer = null;
    let pingFailures = 0;
    let lastUploadProgress = 0;

    async function isServerReachable() {
        // Upload progress already proves the connection works
        if (Date.now() - lastUploadProgress < 5000) return true;

        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), PING_TIMEOUT);
        try {
            const resp = await fetch('/api/ping', { cache: 'no-store', signal: controller.signal });
            return resp.ok;
        } catch {
            return false;
        } finally {
            clearTimeout(timeout);
        }
    }

    async function checkConnection() {
        clearTimeout(pingTimer);
        if (document.hidden) return; // resumes on visibilitychange

        const ok = await isServerReachable();
        pingFailures = ok ? 0 : pingFailures + 1;
        // One failure can be a brief Wi-Fi hiccup, so wait for a second
        if (ok || pingFailures >= 2) showConnected(ok);

        clearTimeout(pingTimer);
        pingTimer = setTimeout(checkConnection, ok ? 5000 : 2000);
    }

    function showConnected(connected) {
        const label = connected ? 'Connected' : 'Disconnected';
        const dot = $('#connection-status');
        dot.classList.toggle('status-connected', connected);
        dot.classList.toggle('status-disconnected', !connected);
        dot.title = label;
        dot.setAttribute('aria-label', label);
        const banner = $('#connection-banner');
        banner.style.display = connected ? 'none' : 'block';
        // Move the page down so the banner does not cover it
        $('.app-main').style.paddingTop = connected ? '' : banner.offsetHeight + 'px';
    }

    function initConnectionStatus() {
        document.addEventListener('visibilitychange', checkConnection);
        checkConnection();
    }

    // ---------------------------------------------------------------
    // PIN Authentication
    // ---------------------------------------------------------------
    function showPinModal() {
        const modal = $('#pin-modal');
        modal.style.display = 'flex';
        const input = $('#pin-input');
        input.value = '';
        input.focus();
    }

    function initPin() {
        if (window.__PIN_REQUIRED__) {
            // Check if we have a stored PIN
            const storedPin = sessionStorage.getItem('pin');
            if (storedPin) {
                PIN_HEADER = storedPin;
                // Verify it's still valid
                fetch('/api/stats', { headers: { 'X-Pin': storedPin } })
                    .then(r => {
                        if (r.status === 401) {
                            sessionStorage.removeItem('pin');
                            showPinModal();
                        }
                    });
            } else {
                showPinModal();
            }
        }

        $('#pin-submit').addEventListener('click', submitPin);
        $('#pin-input').addEventListener('keydown', (e) => {
            if (e.key === 'Enter') submitPin();
        });
    }

    async function submitPin() {
        const pin = $('#pin-input').value.trim();
        if (!pin) return;

        try {
            const resp = await fetch('/api/auth', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ pin }),
            });
            const data = await resp.json();
            if (data.ok) {
                PIN_HEADER = pin;
                sessionStorage.setItem('pin', pin);
                $('#pin-modal').style.display = 'none';
                initApp();
            } else {
                $('#pin-error').textContent = data.error || 'Incorrect PIN';
                $('#pin-error').style.display = 'block';
                $('#pin-input').value = '';
                $('#pin-input').focus();
            }
        } catch (e) {
            $('#pin-error').textContent = 'Connection error. Please try again.';
            $('#pin-error').style.display = 'block';
        }
    }

    // ---------------------------------------------------------------
    // Navigation
    // ---------------------------------------------------------------
    function initNavigation() {
        $$('.nav-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const page = btn.dataset.page;
                switchPage(page);
            });
        });
    }

    function switchPage(page) {
        state.currentPage = page;

        // Update nav buttons
        $$('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.page === page));

        // Update pages
        $$('.page').forEach(p => p.classList.toggle('active', p.id === `page-${page}`));

        // Load page-specific data
        if (page === 'files') {
            loadFiles(state.currentPath);
        } else if (page === 'settings') {
            loadSettings();
            loadStats();
        } else if (page === 'upload') {
            loadSubfolders();
        }
    }

    // ---------------------------------------------------------------
    // Upload: Subfolder management
    // ---------------------------------------------------------------
    async function loadSubfolders() {
        try {
            const resp = await apiFetch('/api/subfolders');
            const data = await resp.json();

            const select = $('#subfolder-select');
            const currentVal = select.value;
            select.innerHTML = '<option value="">Root folder</option>';
            (data.folders || []).forEach(f => {
                const opt = document.createElement('option');
                opt.value = f;
                opt.textContent = f;
                select.appendChild(opt);
            });
            // Restore selection if still exists
            if (currentVal) select.value = currentVal;

            // Show the folder name only; the full path is on the Settings page
            if (data.root) {
                const name = data.root.split(/[\\/]/).filter(Boolean).pop() || data.root;
                $('#upload-root').textContent = `Saving to "${name}" on your PC`;
                $('#upload-root').title = data.root;
            }
        } catch (e) {
            console.error('Failed to load subfolders:', e);
        }
    }

    function initSubfolderUI() {
        $('#btn-new-subfolder').addEventListener('click', () => {
            const form = $('#new-subfolder-form');
            form.style.display = form.style.display === 'none' ? 'block' : 'none';
            if (form.style.display === 'block') {
                $('#new-subfolder-input').value = '';
                $('#new-subfolder-input').focus();
            }
        });

        $('#btn-create-subfolder').addEventListener('click', createSubfolder);
        $('#btn-cancel-subfolder').addEventListener('click', () => {
            $('#new-subfolder-form').style.display = 'none';
        });

        $('#new-subfolder-input').addEventListener('keydown', (e) => {
            if (e.key === 'Enter') createSubfolder();
        });
    }

    async function createSubfolder() {
        const input = $('#new-subfolder-input');
        const name = input.value.trim();
        if (!name) return;

        try {
            const resp = await apiFetch('/api/create-subfolder', {
                method: 'POST',
                headers: { ...apiHeaders(), 'Content-Type': 'application/json' },
                body: JSON.stringify({ name }),
            });
            const data = await resp.json();
            if (data.ok) {
                await loadSubfolders();
                $('#subfolder-select').value = data.name;
                $('#new-subfolder-form').style.display = 'none';
            } else {
                alert(data.error || 'Failed to create folder');
            }
        } catch (e) {
            alert('Connection error');
        }
    }

    // ---------------------------------------------------------------
    // Upload: File selection
    // ---------------------------------------------------------------
    function initFileSelection() {
        const dropZone = $('#drop-zone');
        const fileInput = $('#file-input');
        const chooseBtn = $('#btn-choose-files');

        chooseBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            fileInput.click();
        });

        dropZone.addEventListener('click', () => {
            fileInput.click();
        });

        fileInput.addEventListener('change', () => {
            if (fileInput.files.length > 0) {
                addFilesToQueue(fileInput.files);
            }
        });

        // Drag & drop (desktop)
        dropZone.addEventListener('dragover', (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.add('drag-over');
        });

        dropZone.addEventListener('dragleave', (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove('drag-over');
        });

        dropZone.addEventListener('drop', (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove('drag-over');
            if (e.dataTransfer.files.length > 0) {
                addFilesToQueue(e.dataTransfer.files);
            }
        });
    }

    function addFilesToQueue(fileList) {
        const files = Array.from(fileList);
        files.forEach(file => {
            state.uploadQueue.push({
                id: nextUploadId++,
                file,
                status: 'waiting', // waiting, uploading, done, error
                progress: 0,
                error: null,
                xhr: null,
                bytesUploaded: 0,
            });
        });

        state.totalBytes = state.uploadQueue.reduce((sum, item) => sum + item.file.size, 0);
        showUploadPanel();
        renderUploadList();
        updateUploadStats();
    }

    function showUploadPanel() {
        $('#upload-panel').style.display = 'block';
        setQueueLayout(true);
        $('#upload-count').textContent = state.uploadQueue.length;

        const hasWaiting = state.uploadQueue.some(i => i.status === 'waiting');
        const hasFailed = state.uploadQueue.some(i => i.status === 'error');
        const allDone = state.uploadQueue.every(i => i.status === 'done' || i.status === 'error');

        $('#btn-start-upload').style.display = (hasWaiting && !state.uploading) ? 'flex' : 'none';
        $('#btn-cancel-upload').style.display = state.uploading ? 'flex' : 'none';
        $('#btn-retry-failed').style.display = (hasFailed && !state.uploading) ? 'flex' : 'none';
        $('#btn-clear-queue').style.display = (allDone && !state.uploading) ? 'flex' : 'none';
    }

    // With files queued, shrink the picker and show the pinned upload bar
    function setQueueLayout(hasFiles) {
        $('#drop-zone').classList.toggle('compact', hasFiles);
        $('#btn-choose-files').textContent = hasFiles ? 'Add More Files' : 'Choose Files';
        $('#btn-choose-files').classList.toggle('btn-primary', !hasFiles);
        $('#btn-choose-files').classList.toggle('btn-ghost', hasFiles);
        $('#upload-bar').style.display = hasFiles ? 'block' : 'none';
        $('#page-upload').classList.toggle('has-upload-bar', hasFiles);
    }

    function renderUploadList() {
        const container = $('#upload-list');
        container.innerHTML = '';

        state.uploadQueue.forEach(item => {
            const div = document.createElement('div');
            div.className = 'upload-item';
            div.dataset.id = item.id;

            let statusHtml = '';
            let progressHtml = '';

            switch (item.status) {
                case 'waiting':
                    statusHtml = '<span class="upload-item-status status-waiting">⏳</span>';
                    break;
                case 'uploading':
                    statusHtml = '<span class="upload-item-status status-uploading">↑</span>';
                    progressHtml = `
                        <div class="upload-item-progress">
                            <div class="progress-bar">
                                <div class="progress-fill" style="width: ${item.progress}%"></div>
                            </div>
                        </div>`;
                    break;
                case 'done':
                    statusHtml = '<span class="upload-item-status status-done">✓</span>';
                    break;
                case 'error':
                    statusHtml = '<span class="upload-item-status status-error" title="' + escapeHtml(item.error || 'Error') + '">✗</span>';
                    break;
            }

            const icon = fileTypeIcon('file', item.file.name);

            div.innerHTML = `
                <span class="upload-item-icon">${icon}</span>
                <span class="upload-item-name" title="${escapeHtml(item.file.name)}">${escapeHtml(item.file.name)}</span>
                <span class="upload-item-size">${formatSize(item.file.size)}</span>
                ${progressHtml}
                ${statusHtml}
            `;

            container.appendChild(div);
        });
    }

    function updateUploadItemUI(item) {
        const el = $(`.upload-item[data-id="${item.id}"]`);
        if (!el) return;

        // Just re-render this one item efficiently
        let statusHtml = '';
        let progressHtml = '';

        switch (item.status) {
            case 'waiting':
                statusHtml = '<span class="upload-item-status status-waiting">⏳</span>';
                break;
            case 'uploading':
                statusHtml = '<span class="upload-item-status status-uploading">↑</span>';
                progressHtml = `
                    <div class="upload-item-progress">
                        <div class="progress-bar">
                            <div class="progress-fill" style="width: ${item.progress}%"></div>
                        </div>
                    </div>`;
                break;
            case 'done':
                statusHtml = '<span class="upload-item-status status-done">✓</span>';
                break;
            case 'error':
                statusHtml = '<span class="upload-item-status status-error" title="' + escapeHtml(item.error || 'Error') + '">✗</span>';
                break;
        }

        const icon = fileTypeIcon('file', item.file.name);
        el.innerHTML = `
            <span class="upload-item-icon">${icon}</span>
            <span class="upload-item-name" title="${escapeHtml(item.file.name)}">${escapeHtml(item.file.name)}</span>
            <span class="upload-item-size">${formatSize(item.file.size)}</span>
            ${progressHtml}
            ${statusHtml}
        `;
    }

    function updateUploadStats() {
        const total = state.uploadQueue.length;
        const done = state.uploadQueue.filter(i => i.status === 'done').length;
        const failed = state.uploadQueue.filter(i => i.status === 'error').length;

        // Calculate bytes uploaded
        const bytesUploaded = state.uploadQueue.reduce((sum, item) => {
            if (item.status === 'done') return sum + item.file.size;
            if (item.status === 'uploading') return sum + item.bytesUploaded;
            return sum;
        }, 0);

        const percent = state.totalBytes > 0 ? Math.round((bytesUploaded / state.totalBytes) * 100) : 0;

        $('#overall-progress-fill').style.width = percent + '%';
        $('#overall-progress-text').textContent = percent + '%';
        $('#stat-files').textContent = `${done}${failed > 0 ? ' (' + failed + ' failed)' : ''} / ${total}`;
        $('#stat-uploaded').textContent = formatSize(bytesUploaded);

        // Speed
        if (state.uploading && state.uploadStartTime > 0) {
            const elapsed = (Date.now() - state.uploadStartTime) / 1000;
            if (elapsed > 0.5) {
                const speed = bytesUploaded / elapsed;
                $('#stat-speed').textContent = formatSpeed(speed);
            }
        }

        // Update badge
        const remaining = total - done - failed;
        $('#upload-count').textContent = remaining > 0 ? remaining : total;
    }

    // ---------------------------------------------------------------
    // Upload: Engine (concurrent XHR uploads)
    // ---------------------------------------------------------------
    function initUploadButtons() {
        $('#btn-start-upload').addEventListener('click', startUpload);
        $('#btn-cancel-upload').addEventListener('click', cancelUpload);
        $('#btn-retry-failed').addEventListener('click', retryFailed);
        $('#btn-clear-queue').addEventListener('click', clearQueue);
    }

    function startUpload() {
        state.uploading = true;
        state.activeUploads = 0;
        state.uploadStartTime = Date.now();
        showUploadPanel();

        // Launch concurrent workers
        for (let i = 0; i < CONCURRENT_UPLOADS; i++) {
            uploadNext();
        }
    }

    function uploadNext() {
        if (!state.uploading) return;

        // Find next waiting item
        const item = state.uploadQueue.find(i => i.status === 'waiting');
        if (!item) {
            // Check if all done
            if (state.activeUploads === 0) {
                uploadComplete();
            }
            return;
        }

        state.activeUploads++;
        item.status = 'uploading';
        item.progress = 0;
        item.bytesUploaded = 0;
        updateUploadItemUI(item);

        const formData = new FormData();
        formData.append('file', item.file);
        const subfolder = $('#subfolder-select').value;
        if (subfolder) formData.append('subfolder', subfolder);

        const xhr = new XMLHttpRequest();
        item.xhr = xhr;

        xhr.upload.addEventListener('progress', (e) => {
            lastUploadProgress = Date.now();
            if (e.lengthComputable) {
                item.progress = Math.round((e.loaded / e.total) * 100);
                item.bytesUploaded = e.loaded;
                updateUploadItemUI(item);
                updateUploadStats();
            }
        });

        xhr.addEventListener('load', () => {
            state.activeUploads--;
            item.xhr = null;

            if (xhr.status >= 200 && xhr.status < 300) {
                item.status = 'done';
                item.progress = 100;
                item.bytesUploaded = item.file.size;
            } else {
                item.status = 'error';
                try {
                    const resp = JSON.parse(xhr.responseText);
                    item.error = resp.error || `Server error (${xhr.status})`;
                } catch {
                    item.error = `Upload failed (HTTP ${xhr.status})`;
                }
            }

            updateUploadItemUI(item);
            updateUploadStats();
            showUploadPanel();
            uploadNext();
        });

        xhr.addEventListener('error', () => {
            state.activeUploads--;
            item.xhr = null;
            item.status = 'error';
            item.error = 'Network error — connection lost';
            updateUploadItemUI(item);
            updateUploadStats();
            showUploadPanel();
            uploadNext();
        });

        xhr.addEventListener('abort', () => {
            state.activeUploads--;
            item.xhr = null;
            item.status = 'error';
            item.error = 'Upload cancelled';
            updateUploadItemUI(item);
            updateUploadStats();
            showUploadPanel();
        });

        xhr.open('POST', '/api/upload');
        if (PIN_HEADER) xhr.setRequestHeader('X-Pin', PIN_HEADER);
        xhr.send(formData);
    }

    function cancelUpload() {
        state.uploading = false;

        // Abort active XHRs
        state.uploadQueue.forEach(item => {
            if (item.status === 'uploading' && item.xhr) {
                item.xhr.abort();
            }
        });

        showUploadPanel();
    }

    function retryFailed() {
        state.uploadQueue.forEach(item => {
            if (item.status === 'error') {
                item.status = 'waiting';
                item.progress = 0;
                item.error = null;
                item.bytesUploaded = 0;
            }
        });

        renderUploadList();
        updateUploadStats();
        startUpload();
    }

    function clearQueue() {
        state.uploadQueue = [];
        state.totalBytes = 0;
        state.uploadedBytes = 0;
        state.completedCount = 0;
        state.failedCount = 0;
        state.uploading = false;

        $('#upload-panel').style.display = 'none';
        setQueueLayout(false);
        $('#upload-list').innerHTML = '';
        $('#overall-progress-fill').style.width = '0%';
        $('#overall-progress-text').textContent = '0%';
        $('#stat-files').textContent = '0 / 0';
        $('#stat-speed').textContent = '—';
        $('#stat-uploaded').textContent = '0 B';

        // Reset file input so same files can be selected again
        $('#file-input').value = '';
    }

    function uploadComplete() {
        state.uploading = false;
        showUploadPanel();

        const done = state.uploadQueue.filter(i => i.status === 'done').length;
        const failed = state.uploadQueue.filter(i => i.status === 'error').length;
        const total = state.uploadQueue.length;

        // Show speed as final average
        if (state.uploadStartTime > 0) {
            const elapsed = (Date.now() - state.uploadStartTime) / 1000;
            const totalUploaded = state.uploadQueue
                .filter(i => i.status === 'done')
                .reduce((sum, i) => sum + i.file.size, 0);
            if (elapsed > 0) {
                $('#stat-speed').textContent = formatSpeed(totalUploaded / elapsed) + ' avg';
            }
        }
    }

    // ---------------------------------------------------------------
    // Files: Browser
    // ---------------------------------------------------------------
    async function loadFiles(path) {
        state.currentPath = path || '';
        state.selectedFiles.clear();
        updateSelectActions();
        $('#btn-select-all').style.display = 'none';

        const container = $('#file-list');
        container.innerHTML = '<div class="loading-spinner"><div class="spinner"></div><p>Loading files...</p></div>';

        try {
            const url = '/api/files/' + encodeURIComponent(path || '').replace(/%2F/g, '/');
            const resp = await apiFetch(url);
            const data = await resp.json();

            if (data.error) {
                container.innerHTML = `<div class="empty-state"><div class="empty-state-icon">⚠️</div><div class="empty-state-text">${escapeHtml(data.error)}</div></div>`;
                return;
            }

            state.fileItems = data.items || [];
            const hasFiles = state.fileItems.some(i => i.type !== 'folder');
            $('#btn-select-all').style.display = hasFiles ? 'block' : 'none';
            renderBreadcrumbs(data.breadcrumbs || []);
            sortAndRenderFiles();

        } catch (e) {
            container.innerHTML = '<div class="empty-state"><div class="empty-state-icon">❌</div><div class="empty-state-text">Failed to load files. Check your connection.</div></div>';
        }
    }

    function renderBreadcrumbs(crumbs) {
        const container = $('#breadcrumbs');
        container.innerHTML = '';
        crumbs.forEach((crumb, i) => {
            const a = document.createElement('a');
            a.className = 'crumb';
            a.textContent = crumb.name;
            a.href = '#';
            a.addEventListener('click', (e) => {
                e.preventDefault();
                loadFiles(crumb.path);
            });
            container.appendChild(a);
        });
    }

    function sortAndRenderFiles() {
        const items = [...state.fileItems];

        // Folders first, then sort
        const folders = items.filter(i => i.type === 'folder');
        const files = items.filter(i => i.type !== 'folder');

        const sortFn = (a, b) => {
            let valA, valB;
            switch (state.sortKey) {
                case 'size':
                    valA = a.size || 0;
                    valB = b.size || 0;
                    break;
                case 'modified':
                    valA = a.modified || 0;
                    valB = b.modified || 0;
                    break;
                default: // name
                    valA = (a.name || '').toLowerCase();
                    valB = (b.name || '').toLowerCase();
                    if (state.sortDir === 'asc') return valA < valB ? -1 : valA > valB ? 1 : 0;
                    return valA > valB ? -1 : valA < valB ? 1 : 0;
            }
            if (state.sortDir === 'asc') return valA - valB;
            return valB - valA;
        };

        folders.sort(sortFn);
        files.sort(sortFn);

        const sorted = [...folders, ...files];
        renderFileList(sorted);
    }

    function renderFileList(items) {
        const container = $('#file-list');

        if (items.length === 0) {
            container.innerHTML = '<div class="empty-state"><div class="empty-state-icon">📂</div><div class="empty-state-text">This folder is empty</div></div>';
            return;
        }

        container.innerHTML = '';

        items.forEach(item => {
            const div = document.createElement('div');
            const isFolder = item.type === 'folder';
            const itemPath = state.currentPath
                ? state.currentPath + '/' + item.name
                : item.name;

            div.className = `file-item${isFolder ? ' folder' : ''}`;
            div.dataset.name = item.name;
            div.dataset.path = itemPath;

            let iconHtml;
            if (!isFolder && item.can_thumbnail) {
                const thumbUrl = '/api/thumbnail/' + encodeURIComponent(itemPath).replace(/%2F/g, '/');
                iconHtml = `<img class="file-thumb" src="${thumbUrl}" alt="" loading="lazy" onerror="this.outerHTML='<span class=\\'file-icon\\'>${fileTypeIcon(item.type, item.name)}</span>'">`;
            } else {
                iconHtml = `<span class="file-icon">${fileTypeIcon(item.type, item.name)}</span>`;
            }

            const metaHtml = isFolder
                ? `<span>${item.children} item${item.children !== 1 ? 's' : ''}</span><span>${item.modified_formatted || ''}</span>`
                : `<span>${item.size_formatted || ''}</span><span>${item.modified_formatted || ''}</span>`;

            const downloadBtnHtml = isFolder ? '' : `
                <div class="file-actions">
                    <button class="btn btn-sm btn-ghost btn-download" data-path="${escapeHtml(itemPath)}" title="Download">⬇</button>
                </div>`;

            div.innerHTML = `
                ${isFolder ? '' : '<div class="file-checkbox"></div>'}
                ${iconHtml}
                <div class="file-info">
                    <div class="file-name">${escapeHtml(item.name)}</div>
                    <div class="file-meta">${metaHtml}</div>
                </div>
                ${downloadBtnHtml}
            `;

            // Click handlers
            if (isFolder) {
                div.addEventListener('click', () => loadFiles(itemPath));
            } else {
                div.addEventListener('click', (e) => {
                    // Don't toggle if download button was clicked
                    if (e.target.closest('.btn-download')) return;
                    toggleFileSelection(itemPath, div);
                });

                const downloadBtn = div.querySelector('.btn-download');
                if (downloadBtn) {
                    downloadBtn.addEventListener('click', (e) => {
                        e.stopPropagation();
                        downloadSingleFile(downloadBtn.dataset.path);
                    });
                }
            }

            container.appendChild(div);
        });
    }

    function toggleFileSelection(path, el) {
        if (state.selectedFiles.has(path)) {
            state.selectedFiles.delete(path);
            el.classList.remove('selected');
        } else {
            state.selectedFiles.add(path);
            el.classList.add('selected');
        }
        updateSelectActions();
    }

    function updateSelectActions() {
        const count = state.selectedFiles.size;
        const bar = $('#select-actions');
        bar.style.display = count > 0 ? 'flex' : 'none';
        $('#select-count').textContent = count;
    }

    function initSortButtons() {
        $$('.sort-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const key = btn.dataset.sort;
                if (state.sortKey === key) {
                    state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
                } else {
                    state.sortKey = key;
                    state.sortDir = 'asc';
                }

                // Update button labels
                $$('.sort-btn').forEach(b => {
                    b.classList.toggle('active', b.dataset.sort === state.sortKey);
                    if (b.dataset.sort === state.sortKey) {
                        const arrow = state.sortDir === 'asc' ? '↑' : '↓';
                        const labels = { name: 'Name', size: 'Size', modified: 'Date' };
                        b.textContent = `${labels[state.sortKey]} ${arrow}`;
                    } else {
                        const labels = { name: 'Name', size: 'Size', modified: 'Date' };
                        b.textContent = labels[b.dataset.sort];
                    }
                });

                sortAndRenderFiles();
            });
        });
    }

    function initSelectButtons() {
        $('#btn-select-all').addEventListener('click', () => {
            state.fileItems.filter(i => i.type !== 'folder').forEach(item => {
                const path = state.currentPath
                    ? state.currentPath + '/' + item.name
                    : item.name;
                state.selectedFiles.add(path);
            });
            // Update UI
            $$('.file-item:not(.folder)').forEach(el => el.classList.add('selected'));
            updateSelectActions();
        });

        $('#btn-deselect-all').addEventListener('click', () => {
            state.selectedFiles.clear();
            $$('.file-item').forEach(el => el.classList.remove('selected'));
            updateSelectActions();
        });

        $('#btn-download-selected').addEventListener('click', downloadSelected);
    }

    // ---------------------------------------------------------------
    // Downloads
    // ---------------------------------------------------------------
    function downloadSingleFile(path) {
        const url = '/api/download/' + encodeURIComponent(path).replace(/%2F/g, '/');
        const a = document.createElement('a');
        a.href = url;
        a.download = '';
        // For PIN auth, we rely on session cookie
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
    }

    async function downloadSelected() {
        const files = Array.from(state.selectedFiles);
        if (files.length === 0) return;

        if (files.length === 1) {
            downloadSingleFile(files[0]);
            return;
        }

        // Show ZIP overlay
        const overlay = $('#zip-overlay');
        overlay.style.display = 'flex';
        $('#zip-info').textContent = `${files.length} files selected`;

        try {
            const resp = await apiFetch('/api/download-zip', {
                method: 'POST',
                headers: { ...apiHeaders(), 'Content-Type': 'application/json' },
                body: JSON.stringify({ files }),
            });

            if (!resp.ok) {
                const data = await resp.json().catch(() => ({}));
                throw new Error(data.error || 'Download failed');
            }

            // Download the ZIP
            const blob = await resp.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `download_${new Date().toISOString().slice(0, 10)}.zip`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);

        } catch (e) {
            alert('Download failed: ' + e.message);
        } finally {
            overlay.style.display = 'none';
        }
    }

    // ---------------------------------------------------------------
    // Settings
    // ---------------------------------------------------------------
    async function loadSettings() {
        try {
            const resp = await apiFetch('/api/config');
            const data = await resp.json();

            $('#setting-folder').textContent = data.upload_folder || 'Not configured';
            $('#setting-port').textContent = data.port || '—';
            $('#setting-max-size').value = data.max_upload_size_mb || 8192;
            $('#setting-concurrency').value = data.concurrent_uploads || 3;
            $('#setting-overwrite').value = data.overwrite_existing ? 'true' : 'false';
            $('#setting-pin').value = data.pin_enabled ? '••••' : '';
            $('#setting-pin').placeholder = data.pin_enabled ? 'PIN is set (enter new to change)' : 'No PIN (disabled)';
        } catch (e) {
            console.error('Failed to load settings:', e);
        }
    }

    async function loadStats() {
        try {
            const resp = await apiFetch('/api/stats');
            const data = await resp.json();

            $('#stats-uploaded').textContent = data.files_uploaded;
            $('#stats-downloaded').textContent = data.files_downloaded;
            $('#stats-received').textContent = data.bytes_received_formatted;
            $('#stats-sent').textContent = data.bytes_sent_formatted;
        } catch (e) {
            console.error('Failed to load stats:', e);
        }
    }

    function initSettings() {
        $('#btn-save-settings').addEventListener('click', async () => {
            const updates = {};

            const maxSize = parseInt($('#setting-max-size').value);
            if (maxSize) updates.max_upload_size_mb = maxSize;

            const concurrency = parseInt($('#setting-concurrency').value);
            if (concurrency) {
                updates.concurrent_uploads = concurrency;
                CONCURRENT_UPLOADS = concurrency;
            }

            updates.overwrite_existing = $('#setting-overwrite').value === 'true';

            const pin = $('#setting-pin').value.trim();
            if (pin && pin !== '••••') {
                updates.pin = pin;
            } else if (pin === '') {
                updates.pin = '';
            }

            try {
                const resp = await apiFetch('/api/config', {
                    method: 'POST',
                    headers: { ...apiHeaders(), 'Content-Type': 'application/json' },
                    body: JSON.stringify(updates),
                });
                const data = await resp.json();
                if (data.ok) {
                    const saved = $('#settings-saved');
                    saved.style.display = 'block';
                    setTimeout(() => { saved.style.display = 'none'; }, 2000);
                    loadSettings();
                } else {
                    alert(data.error || 'Failed to save settings');
                }
            } catch (e) {
                alert('Failed to save settings');
            }
        });
    }

    // ---------------------------------------------------------------
    // Initialization
    // ---------------------------------------------------------------
    function initApp() {
        loadSubfolders();
        // Pre-load concurrency setting
        apiFetch('/api/config')
            .then(r => r.json())
            .then(data => {
                if (data.concurrent_uploads) {
                    CONCURRENT_UPLOADS = data.concurrent_uploads;
                }
            })
            .catch(() => {});
    }

    // Boot
    document.addEventListener('DOMContentLoaded', () => {
        initNavigation();
        initFileSelection();
        initSubfolderUI();
        initUploadButtons();
        initSortButtons();
        initSelectButtons();
        initSettings();
        initPin();
        initConnectionStatus();

        if (!window.__PIN_REQUIRED__) {
            initApp();
        }
    });

})();
