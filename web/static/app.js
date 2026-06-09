// ── DOM Elements ──────────────────────────────────────────────────────────
const form = document.getElementById('taskForm');
const urlInput = document.getElementById('urlInput');
const submitBtn = document.getElementById('submitBtn');
const statusCard = document.getElementById('statusCard');
const statusBadge = document.getElementById('statusBadge');
const statusText = document.getElementById('statusText');
const toolbarArea = document.getElementById('toolbarArea');
const videoGrid = document.getElementById('videoGrid');
const pagination = document.getElementById('pagination');
const completeCard = document.getElementById('completeCard');
const completeStats = document.getElementById('completeStats');
const errorCard = document.getElementById('errorCard');
const errorMsg = document.getElementById('errorMsg');
// ── State ─────────────────────────────────────────────────────────────────
let currentTaskId = null;
let ws = null;
let allVideos = [];
let selectedIds = new Set();
let currentPage = 1;
let hasMore = false;
let loadedPages = new Set([1]);
let taskHasMore = false;
let taskTotal = 0;
let totalVideosBackend = 0;
let pageSizes = {};

function resetPaginationState() {
    allVideos = [];
    selectedIds.clear();
    currentPage = 1;
    hasMore = false;
    loadedPages = new Set([1]);
    totalVideosBackend = 0;
    pageSizes = {};
}

// ── Helpers ───────────────────────────────────────────────────────────────
function show(el) { if (el) el.classList.remove('hidden'); }
function hide(el) { if (el) el.classList.add('hidden'); }
function formatNum(n) { return n ? Number(n).toLocaleString() : '0'; }

const loadingSpinner = document.getElementById('loadingSpinner');
const loadingText = document.getElementById('loadingText');

// ── Status bar ────────────────────────────────────────────────────────────
function updateStatus(status, text) {
    const map = {
        pending:  ['bg-gray-100', 'text-gray-700', '等待中'],
        listing:  ['bg-blue-100', 'text-blue-700', '解析中'],
        selecting:['bg-indigo-100', 'text-indigo-700', '待选择'],
        downloading:['bg-amber-100', 'text-amber-700', '下载中'],
        completed:['bg-green-100', 'text-green-700', '已完成'],
        failed:   ['bg-red-100', 'text-red-700', '失败'],
    };
    const [bg, textColor, label] = map[status] || map.pending;
    statusBadge.className = `px-3 py-1 rounded-full text-xs font-medium ${bg} ${textColor}`;
    statusBadge.textContent = label;
    if (text) statusText.textContent = text;
    show(statusCard);
}

// ── Video Table ────────────────────────────────────────────────────────────
function createVideoRow(video) {
    const tr = document.createElement('tr');
    tr.className = 'border-b border-gray-50 hover:bg-gray-50 transition fade-in';
    tr.id = `row-${video.id}`;

    tr.innerHTML = `
        <td class="px-1 md:px-3 py-2">
            <input type="checkbox" class="video-checkbox w-4 h-4 rounded accent-pink-500"
                   data-vid="${video.id}" onchange="toggleSelect('${video.id}', this.checked)">
        </td>
        <td class="px-1 md:px-2 py-2">
            <div class="w-12 h-9 md:w-20 md:h-14 bg-gray-200 rounded overflow-hidden cursor-pointer flex-shrink-0"
                 onclick="window.open('https://www.douyin.com/video/${video.id}', '_blank')">
                ${video.cover ? `<img src="${video.cover}" alt="" class="w-full h-full object-cover" loading="lazy"
                     onerror="this.innerHTML='🎬'">` : '🎬'}
            </div>
        </td>
        <td class="px-1 md:px-2 py-2 min-w-[80px] md:min-w-[200px]">
            <div class="text-xs md:text-sm font-medium text-gray-800 line-clamp-2 cursor-pointer hover:text-pink-500"
                 onclick="window.open('https://www.douyin.com/video/${video.id}', '_blank')"
                 title="${video.title || ''}">${video.title || '(无标题)'}</div>
            <div class="text-xs text-gray-400 mt-1">@${video.author || '未知'}</div>
        </td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600">${formatNum(video.likes)}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden sm:table-cell">${formatNum(video.comments)}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden md:table-cell">${formatNum(video.collects)}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden lg:table-cell">${formatNum(video.shares)}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-600 hidden xl:table-cell">${formatNum(video.views)}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs text-gray-400 hidden sm:table-cell">${video.duration || '-'}</td>
        <td class="px-1 md:px-2 py-2 text-center text-xs">
            ${(video.status === 'downloaded' || video.file_path) ? '<span class="text-green-600">✅</span>' :
              '<span class="text-gray-300">—</span>'}
        </td>
        <td class="px-2 md:px-3 py-2 text-center">
            <div class="flex items-center justify-center gap-0.5 md:gap-1">
                <button onclick="downloadSingle('${video.id}')"
                        class="px-1.5 md:px-2 py-1 text-xs bg-green-50 hover:bg-green-100 text-green-600 rounded transition"
                        title="下载">下</button>
                ${video.download_url_http ? `
                <button onclick="saveToLocal('${video.download_url_http}')"
                        class="px-1.5 md:px-2 py-1 text-xs bg-teal-50 hover:bg-teal-100 text-teal-600 rounded transition"
                        title="保存到本地">💾</button>` : ''}
                <button onclick="analyzeSingle('${video.id}')"
                        class="px-1.5 md:px-2 py-1 text-xs bg-amber-50 hover:bg-amber-100 text-amber-600 rounded transition"
                        title="文案">文</button>
            </div>
        </td>`;
    return tr;
}

function updateVideoStatus(videoId, status) {
    // Status column shows download state; update the data for re-renders
    const v = allVideos.find(v => v.id === videoId);
    if (v) v.status = status;
}

function saveToLocal(url) {
    fetch(url).then(r => r.blob()).then(blob => {
        const u = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = u;
        a.download = url.split('/').pop() || 'video.mp4';
        document.body.appendChild(a); a.click(); a.remove();
        URL.revokeObjectURL(u);
    });
}

function downloadSingle(videoId) {
    selectedIds.clear();
    selectedIds.add(videoId);
    startBatchDownload();
}

async function analyzeSingle(videoId) {
    const v = allVideos.find(v => v.id === videoId);
    const title = v ? (v.title || videoId) : videoId;

    showCopywritingModal('loading', title, '');

    try {
        const resp = await fetch(`/api/videos/${videoId}/analyze`, { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) {
            showCopywritingModal('error', title, '❌ ' + (data.detail || '分析失败'));
            return;
        }
        let text = '';
        if (data.ocr_text) text += data.ocr_text;
        if (data.asr_text) {
            if (text) text += '\n\n';
            text += data.asr_text;
        }
        if (!text) text = '未提取到文案内容';
        showCopywritingModal('result', title, text);
    } catch (e) {
        showCopywritingModal('error', title, '❌ 请求失败: ' + e.message);
    }
}

function showCopywritingModal(mode, title, content) {
    const old = document.getElementById('copywritingModal');
    if (old) old.remove();

    const overlay = document.createElement('div');
    overlay.id = 'copywritingModal';
    overlay.className = 'fixed inset-0 bg-black/60 flex items-center justify-center z-50';
    overlay.innerHTML = `
        <div class="bg-white rounded-2xl p-6 max-w-lg w-full mx-4 shadow-2xl fade-in max-h-[80vh] flex flex-col">
            <div class="flex items-center justify-between mb-3">
                <h3 class="text-lg font-semibold text-gray-800 truncate flex-1">📝 ${escapeHtml(title)}</h3>
                <button onclick="closeCopywritingModal()"
                        class="ml-3 px-3 py-1 bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg text-sm transition">关闭</button>
            </div>
            ${mode === 'loading' ? `
            <div class="flex flex-col items-center justify-center py-12">
                <div class="animate-spin rounded-full h-10 w-10 border-4 border-pink-200 border-t-pink-500 mb-4"></div>
                <p class="text-sm text-gray-500">正在处理中，请耐心等待...</p>
            </div>` : mode === 'error' ? `
            <div class="py-8 text-center">
                <pre class="text-sm text-red-600 whitespace-pre-wrap font-sans">${escapeHtml(content)}</pre>
            </div>` : `
            <div class="overflow-y-auto flex-1">
                <pre class="text-sm text-gray-700 whitespace-pre-wrap font-sans leading-relaxed">${escapeHtml(content)}</pre>
            </div>
            <div class="mt-3 pt-3 border-t border-gray-100">
                <button onclick="copyCopywritingText()"
                        class="w-full py-2.5 bg-pink-500 hover:bg-pink-600 text-white font-medium rounded-xl transition shadow-sm">
                    📋 复制文案
                </button>
            </div>`}
        </div>`;
    document.body.appendChild(overlay);
    overlay._rawText = content;
}

function closeCopywritingModal() {
    const m = document.getElementById('copywritingModal');
    if (m) m.remove();
}

function copyCopywritingText() {
    const m = document.getElementById('copywritingModal');
    if (!m) return;
    const text = m._rawText || '';
    navigator.clipboard.writeText(text).then(() => {
        const btn = m.querySelector('button');
        if (btn) { btn.textContent = '✅ 已复制'; setTimeout(() => { btn.textContent = '📋 复制文案'; }, 2000); }
    }).catch(() => alert('复制失败，请手动复制'));
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

function toggleSelectAll(checked) {
    if (checked) selectAll();
    else deselectAll();
}

// ── Pagination (dynamic page sizes from API) ──────────────────────────
function renderPage() {
    // Estimate total pages: totalVideosBackend / average page size
    const totalLoaded = Object.keys(pageSizes).length;
    const avgPageSize = totalLoaded > 0
        ? Math.round(Object.values(pageSizes).reduce((a, b) => a + b, 0) / totalLoaded)
        : allVideos.length || 18;
    const loadedMax = Math.max(1, ...allVideos.map(v => v._page || 1));
    const estimatedTotal = totalVideosBackend > 0
        ? Math.max(1, Math.ceil(totalVideosBackend / Math.max(1, avgPageSize)))
        : hasMore
            ? loadedMax + 1
            : Math.max(1, Math.ceil(allVideos.length / avgPageSize));

    // Get videos for current page
    let pageVideos = [];
    if (currentPage === 1) {
        // Page 1: use the first pageSizes[1] videos (actual API count)
        const limit = pageSizes[1] || allVideos.length;
        pageVideos = allVideos.slice(0, limit);
    } else if (loadedPages.has(currentPage)) {
        pageVideos = allVideos.filter(v => v._page === currentPage);
    }

    // If page 2+ not loaded yet, show loading & trigger fetch
    const tbody = document.getElementById('videoTableBody');
    if (pageVideos.length === 0 && currentPage > 1 && !loadedPages.has(currentPage)) {
        tbody.innerHTML = '<tr><td colspan="9" class="text-center py-12 text-gray-400">⏳ 正在加载第 ' + currentPage + ' 页...</td></tr>';
        show(pagination);
        fetchTaskPage(currentPage);
        return;
    }

    tbody.innerHTML = '';
    pageVideos.forEach((v) => {
        const row = createVideoRow(v);
        tbody.appendChild(row);
        const cb = row.querySelector('.video-checkbox');
        if (selectedIds.has(v.id)) cb.checked = true;
    });
    // Sync select-all checkbox: checked only when all on this page are selected
    const allSelected = pageVideos.length > 0 && pageVideos.every(v => selectedIds.has(v.id));
    document.getElementById('selectAllCheckbox').checked = allSelected;

    // Pagination
    pagination.innerHTML = '';
    if (estimatedTotal > 1) {
        show(pagination);

        // Calculate range
        const startIdx = currentPage === 1 ? 1
            : (pageSizes[1] || 0) + Object.entries(pageSizes)
                .filter(([p]) => parseInt(p) > 1 && parseInt(p) < currentPage && loadedPages.has(parseInt(p)))
                .reduce((sum, [, c]) => sum + c, 0) + 1;
        const endIdx = startIdx + pageVideos.length - 1;

        const info = document.createElement('span');
        info.className = 'text-xs text-gray-500 mr-3';
        info.textContent = `显示第 ${startIdx}-${endIdx} 个  共 ${totalVideosBackend || allVideos.length} 个视频  第 ${currentPage}/${estimatedTotal} 页`;
        pagination.appendChild(info);

        if (currentPage > 1) {
            const first = navBtn('第一页', 1);
            pagination.appendChild(first);
            const prev = navBtn('上一页', currentPage - 1);
            pagination.appendChild(prev);
        }

        if (currentPage < estimatedTotal) {
            const next = navBtn('下一页', currentPage + 1);
            pagination.appendChild(next);
            const last = navBtn('最后一页', estimatedTotal);
            pagination.appendChild(last);
        }
    } else {
        hide(pagination);
    }

    function navBtn(label, page) {
        const btn = document.createElement('button');
        btn.textContent = label;
        btn.className = 'px-3 py-1 rounded-lg text-xs font-medium bg-gray-100 text-gray-600 hover:bg-gray-200 transition';
        btn.onclick = () => {
            if (!loadedPages.has(page)) {
                btn.disabled = true;
                btn.textContent = '⏳...';
                fetchTaskPage(page);
            } else {
                currentPage = page;
                renderPage();
            }
            videoGrid.scrollIntoView({behavior:'smooth'});
        };
        return btn;
    }
}

// ── Selection ─────────────────────────────────────────────────────────────
function toggleSelect(videoId, checked) {
    if (checked) selectedIds.add(videoId);
    else selectedIds.delete(videoId);
    syncSelectAllCheckbox();
    updateToolbar();
}

function syncSelectAllCheckbox() {
    const count = pageSizes[currentPage] || 18;
    const pageVideos = currentPage === 1
        ? allVideos.slice(0, count)
        : allVideos.filter(v => v._page === currentPage);
    const allSelected = pageVideos.length > 0 && pageVideos.every(v => selectedIds.has(v.id));
    document.getElementById('selectAllCheckbox').checked = allSelected;
}

function selectAll() {
    const count = pageSizes[currentPage] || 18;
    const pageVideos = currentPage === 1
        ? allVideos.slice(0, count)
        : allVideos.filter(v => v._page === currentPage);
    pageVideos.forEach(v => selectedIds.add(v.id));
    renderPage();
    updateToolbar();
}

function deselectAll() {
    selectedIds.clear();
    renderPage();
    updateToolbar();
}

function invertSelection() {
    const count = pageSizes[currentPage] || 18;
    const pageVideos = currentPage === 1
        ? allVideos.slice(0, count)
        : allVideos.filter(v => v._page === currentPage);
    pageVideos.forEach(v => {
        if (selectedIds.has(v.id)) selectedIds.delete(v.id);
        else selectedIds.add(v.id);
    });
    renderPage();
    updateToolbar();
}

function updateToolbar() {
    const count = selectedIds.size;
    // Update status badge text based on selection
    if (count > 0) {
        statusBadge.textContent = `已选中 ${count} 个`;
        statusBadge.className = 'px-3 py-1 rounded-full text-xs font-medium bg-pink-100 text-pink-700';
    } else {
        const curStatus = statusBadge.textContent;
        if (curStatus.includes('已完成') || curStatus.includes('下载完成')) {
            // Keep completion status
        } else {
            statusBadge.textContent = '待选择';
            statusBadge.className = 'px-3 py-1 rounded-full text-xs font-medium bg-indigo-100 text-indigo-700';
        }
    }
    toolbarArea.innerHTML = `
        <button onclick="selectAll()" class="px-3 py-1 text-xs bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg transition">全选</button>
        <button onclick="deselectAll()" class="px-3 py-1 text-xs bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg transition">取消</button>
        <button onclick="invertSelection()" class="px-3 py-1 text-xs bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-lg transition">反选</button>
        <button id="batchDownloadBtn" onclick="startBatchDownload()"
                class="px-4 py-2 text-sm font-medium rounded-xl transition shadow-sm ${count > 0 ? 'bg-pink-500 hover:bg-pink-600 text-white' : 'bg-gray-200 text-gray-400 cursor-not-allowed'}">
            ${count > 0 ? `📥 批量下载 (${count})` : '📥 批量下载'}
        </button>`;
}

// ── Batch Download ────────────────────────────────────────────────────────
let _downloading = false;

async function startBatchDownload() {
    if (selectedIds.size === 0) return;
    if (_downloading) return;
    if (!currentTaskId) { alert('请先解析视频链接'); return; }
    _downloading = true;
    const btn = document.getElementById('batchDownloadBtn');
    btn.disabled = true;
    btn.textContent = '⏳ 检查中...';

    try {
        // Check download status first
        const checkResp = await fetch(`/api/tasks/${currentTaskId}/download/check`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ selected_ids: Array.from(selectedIds) }),
        });
        if (!checkResp.ok) {
            const err = await checkResp.json();
            throw new Error(err.detail || '检查失败');
        }
        const status = await checkResp.json();
        btn.disabled = false;
        updateToolbar();

        // Show confirmation if there are already-downloaded videos
        if (status.downloaded > 0) {
            showDownloadConfirm(status);
        } else {
            doDownload(true);
        }
    } catch (err) {
        alert('启动下载失败: ' + err.message);
        btn.disabled = false;
        updateToolbar();
    }
}

function showDownloadConfirm(status) {
    const overlay = document.createElement('div');
    overlay.id = 'downloadConfirmModal';
    overlay.className = 'fixed inset-0 bg-black/60 flex items-center justify-center z-50';
    overlay.innerHTML = `
        <div class="bg-white rounded-2xl p-6 max-w-sm w-full mx-4 shadow-2xl fade-in">
            <h3 class="text-lg font-semibold text-gray-800 mb-1">📥 下载确认</h3>
            <div class="space-y-2 my-4 text-sm">
                <div class="flex justify-between">
                    <span>已选视频</span><b>${status.total}</b>
                </div>
                <div class="flex justify-between text-green-600">
                    <span>✅ 未下载</span><b>${status.new}</b>
                </div>
                <div class="flex justify-between text-amber-600">
                    <span>⚠️ 已下载</span><b>${status.downloaded}</b>
                </div>
            </div>
            <p class="text-sm text-gray-500 mb-4">已下载的视频如何处理？</p>
            <div class="space-y-2">
                <button onclick="closeDownloadConfirm(); doDownload(true)"
                        class="w-full py-2.5 bg-pink-500 hover:bg-pink-600 text-white font-medium rounded-xl transition">
                    跳过已下载（只下载 ${status.new} 个）
                </button>
                <button onclick="closeDownloadConfirm(); doDownload(false)"
                        class="w-full py-2.5 bg-gray-100 hover:bg-gray-200 text-gray-700 font-medium rounded-xl transition">
                    全部重新下载（${status.total} 个）
                </button>
                <button onclick="closeDownloadConfirm()"
                        class="w-full py-2 bg-white hover:bg-gray-50 text-gray-500 rounded-xl text-sm transition border border-gray-200">
                    取消
                </button>
            </div>
        </div>`;
    document.body.appendChild(overlay);
}

function closeDownloadConfirm() {
    _downloading = false;
    const m = document.getElementById('downloadConfirmModal');
    if (m) m.remove();
}

async function doDownload(skipDownloaded) {
    closeDownloadConfirm();
    hide(completeCard);  // 隐藏上一次的完成卡片
    const count = selectedIds.size;

    // 立即更新状态
    updateStatus('downloading', `正在下载 ${count} 个视频...`);

    try {
        const resp = await fetch(`/api/tasks/${currentTaskId}/download`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                selected_ids: Array.from(selectedIds),
                skip_downloaded: skipDownloaded,
            }),
        });
        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '下载启动失败');
        }
    } catch (err) {
        alert('下载启动失败: ' + err.message);
        updateStatus('selecting', '下载启动失败，请重试');
        updateToolbar();
    }
}

// ── WebSocket ─────────────────────────────────────────────────────────────
function connectWebSocket(taskId) {
    if (ws) ws.close();
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${protocol}//${location.host}/ws/${taskId}`);

    ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        switch (msg.type) {
            case 'task_state':
                if (msg.state.status === 'completed') handleCompleted(msg.state);
                if (msg.state.has_more !== undefined) hasMore = msg.state.has_more;
                if (msg.state.total_videos_backend) statusText.textContent = `共 ${msg.state.total_videos_backend} 个视频`;
                if (msg.state.status === 'selecting' && msg.state.source === 'cache') {
                    updateStatus('selecting', `📦 从缓存加载了 ${msg.state.videos_found} 个视频，正在检查更新...`);
                }
                break;
            case 'task_started':
                updateStatus('listing', `页面类型: ${msg.page_type}`);
                // Show loading spinner in video area
                show(loadingSpinner);
                loadingText.textContent = '正在解析视频...';
                break;
            case 'video_found':
                // Hide loading spinner on first video
                hide(loadingSpinner);
                // Dedup: update if exists, otherwise push
                const existIdx = allVideos.findIndex(v => v.id === msg.video.id);
                if (existIdx >= 0) {
                    allVideos[existIdx] = { ...allVideos[existIdx], ...msg.video };
                } else {
                    allVideos.push(msg.video);
                }
                pageSizes[1] = allVideos.length;
                if (msg.video.status && msg.video.status !== 'pending') {
                    updateVideoStatus(msg.video.id, msg.video.status);
                }
                renderPage();
                show(videoGrid);
                break;
            case 'list_ready':
                hide(loadingSpinner);
                pageSizes[1] = msg.count || allVideos.length;
                if (msg.total_videos_backend > 0) totalVideosBackend = msg.total_videos_backend;
                if (msg.source === 'cache') {
                    updateStatus('listing', '📦 从缓存加载，正在同步最新数据...');
                } else {
                    updateStatus('selecting', '共 ' + (totalVideosBackend || allVideos.length) + ' 个视频');
                }
                updateToolbar();
                submitBtn.disabled = false;
                if (msg.has_more !== undefined) hasMore = msg.has_more;
                renderPage();
                break;
            case 'download_progress':
                updateVideoStatus(msg.video_id, msg.status);
                const v = allVideos.find(v => v.id === msg.video_id);
                if (v) {
                    v.status = msg.status;
                    if (msg.download_url_http) v.download_url_http = msg.download_url_http;
                }
                break;
            case 'task_completed':
                handleCompleted(msg.stats);
                break;
            case 'task_failed':
                hide(loadingSpinner);
                updateStatus('failed', msg.error);
                show(errorCard);
                errorMsg.textContent = msg.error;
                submitBtn.disabled = false;
                break;
        }
    };
    ws.onclose = () => { console.log('WS closed'); };
    ws.onerror = () => { console.log('WS error'); };

    setInterval(() => { if (ws && ws.readyState === WebSocket.OPEN) ws.send('ping'); }, 30000);
}

function handleCompleted(stats) {
    _downloading = false;
    const downloaded = stats.videos_downloaded || 0;
    const failed = stats.videos_failed || 0;
    const skipped = stats.skipped || 0;
    let msg = `下载完成: 成功 ${downloaded}`;
    if (failed > 0) msg += `, 失败 ${failed}`;
    if (skipped > 0) msg += `, 跳过 ${skipped}`;
    updateStatus('completed', msg);
    submitBtn.disabled = false;

    show(completeCard);
    completeStats.textContent = msg;
    setTimeout(() => hide(completeCard), 5000);

    // Auto-trigger browser download for just-downloaded videos
    if (downloaded > 0 && currentTaskId && selectedIds.size > 0) {
        if (selectedIds.size > 1) {
            fetch(`/api/tasks/${currentTaskId}/download/zip`, {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({selected_ids: Array.from(selectedIds)}),
            }).then(r => {
                if (!r.ok) throw new Error('Zip failed');
                return r.blob();
            }).then(blob => {
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url; a.download = `douyin_videos_${currentTaskId.slice(0,8)}.zip`;
                document.body.appendChild(a); a.click(); a.remove();
                URL.revokeObjectURL(url);
            }).catch(e => console.error('Zip download failed:', e));
        } else {
            const onlyId = Array.from(selectedIds)[0];
            const dl = allVideos.find(v => v.id === onlyId);
            if (dl && dl.download_url_http) {
                fetch(dl.download_url_http).then(r => r.blob()).then(blob => {
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = dl.download_url_http.split('/').pop() || 'video.mp4';
                    document.body.appendChild(a); a.click(); a.remove();
                    URL.revokeObjectURL(url);
                });
            }
        }
    }

    // Keep selections after download complete
    updateToolbar();
    renderPage();
}

// ── Form Submit ───────────────────────────────────────────────────────────
// ── Fetch a page from backend (on-demand) ────────────────────────
function fetchTaskPage(pageNum) {
    fetch(`/api/tasks/${currentTaskId}/page/${pageNum}`, { method: 'POST' })
        .then(r => r.json())
        .then(data => {
            if (data.videos) {
                if (data.has_more !== undefined) hasMore = data.has_more;
                if (data.total > totalVideosBackend) totalVideosBackend = data.total;
                pageSizes[pageNum] = data.videos.length;
                data.videos.forEach(v => { v._page = pageNum; allVideos.push(v); });
                loadedPages.add(pageNum);
                currentPage = pageNum;
                renderPage();
            }
        })
        .catch(err => {
            console.error('Fetch page failed:', err);
            alert('加载第 ' + pageNum + ' 页失败: ' + err.message);
        });
}

async function handleSubmit() {
    const url = urlInput.value.trim();
    if (!url) { alert('请输入抖音链接'); return; }

    // Reset
    hide(completeCard); hide(errorCard); hide(videoGrid); hide(pagination); hide(loadingSpinner);
    const tbody = document.getElementById('videoTableBody');
    if (tbody) tbody.innerHTML = '';
    resetPaginationState();
    const selectAllCb = document.getElementById('selectAllCheckbox');
    if (selectAllCb) selectAllCb.checked = false;
    submitBtn.disabled = true;
    updateStatus('pending', '创建任务...');
    statusText.textContent = '';

    try {
        const resp = await fetch('/api/tasks', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url,
                download: false,
                max_videos: 0,
            }),
        });
        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '请求失败');
        }
        const data = await resp.json();
        currentTaskId = data.task_id;
        connectWebSocket(currentTaskId);
    } catch (err) {
        updateStatus('failed', err.message);
        show(errorCard);
        errorMsg.textContent = err.message;
        submitBtn.disabled = false;
        hide(videoGrid);
    }
}

// ── Login ────────────────────────────────────────────────────────────────
let loginPollingTimer = null;

async function startLogin() {
    const btn = document.getElementById('loginBtn');
    btn.disabled = true;
    btn.textContent = '⏳ 正在打开登录窗口...';
    try {
        const resp = await fetch('/api/login', { method: 'POST' });
        const data = await resp.json();
        if (data.success) {
            btn.textContent = '⏳ 请在弹出的浏览器窗口中登录...';
            // Poll for login completion
            loginPollingTimer = setInterval(async () => {
                const cr = await fetch('/api/login/check', { method: 'POST' });
                const cd = await cr.json();
                if (cd.logged_in) {
                    clearInterval(loginPollingTimer);
                    loginPollingTimer = null;
                    btn.textContent = '✅ 已登录';
                    btn.className = 'px-4 py-2 bg-green-500 text-white rounded-xl text-sm font-medium transition';
                    btn.disabled = false;
                }
            }, 3000);
            setTimeout(() => {
                if (loginPollingTimer) {
                    clearInterval(loginPollingTimer);
                    loginPollingTimer = null;
                    btn.textContent = '🔐 登录抖音';
                    btn.disabled = false;
                }
            }, 180000);
        } else {
            btn.textContent = '🔐 登录抖音';
            btn.disabled = false;
            alert('打开登录窗口失败: ' + (data.message || '未知错误'));
        }
    } catch (err) {
        btn.textContent = '🔐 登录抖音';
        btn.disabled = false;
        alert('请求失败: ' + err.message);
    }
}

function showQrModal(qrDataUrl, message) {
    closeQrModal();
    const modal = document.createElement('div');
    modal.id = 'qrModal';
    modal.className = 'fixed inset-0 bg-black/60 flex items-center justify-center z-50';
    modal.innerHTML = `<div class="bg-white rounded-2xl p-6 max-w-sm w-full mx-4 shadow-2xl fade-in">
        <h3 class="text-lg font-semibold text-gray-800 mb-2">📱 抖音扫码登录</h3>
        <p class="text-sm text-gray-500 mb-4">${message}</p>
        <div class="bg-gray-100 rounded-xl p-4 flex items-center justify-center">
            <img src="${qrDataUrl}" alt="登录二维码" class="max-w-full max-h-64 rounded-lg" />
        </div>
        <p class="text-xs text-gray-400 mt-4 text-center">请使用抖音 App 扫描二维码</p>
        <button onclick="closeQrModal()" class="mt-3 w-full py-2 bg-gray-100 hover:bg-gray-200 text-gray-600 rounded-xl text-sm transition">取消</button>
    </div>`;
    document.body.appendChild(modal);
}

function closeQrModal() {
    const m = document.getElementById('qrModal'); if (m) m.remove();
    if (loginPollingTimer) { clearInterval(loginPollingTimer); loginPollingTimer = null; }
}

async function checkLoginStatus() {
    try {
        const r = await fetch('/api/login/status');
        const d = await r.json();
        if (d.logged_in) {
            const b = document.getElementById('loginBtn');
            b.textContent = '✅ 已登录';
            b.className = 'px-4 py-2 bg-green-500 text-white rounded-xl text-sm font-medium transition';
        }
    } catch (e) {}
}

// ── Auth Modal ──────────────────────────────────────────────────────────
let authMode = 'login';  // 'login' | 'register'

let _currentGuestId = '';

async function checkAuthState() {
    try {
        const resp = await fetch('/api/auth/me');
        const el = document.getElementById('userStatus');
        if (resp.ok) {
            const user = await resp.json();
            if (user.type === 'registered') {
                el.innerHTML = `👤 ${user.email}`;
                el.title = '点击退出登录';
                el.onclick = handleLogout;
            } else {
                _currentGuestId = user.user_id.substring(0, 6);
                el.innerHTML = `👤 访客${_currentGuestId}`;
                el.title = '点击注册或登录';
                el.onclick = showAuthModal;
            }
        } else {
            el.innerHTML = '👤 访客';
            el.title = '点击注册或登录';
            el.onclick = showAuthModal;
        }
    } catch (e) {
        document.getElementById('userStatus').innerHTML = '👤 访客';
        document.getElementById('userStatus').onclick = showAuthModal;
    }
}

function showAuthModal() {
    const el = document.getElementById('userStatus');
    if (el.textContent.includes('@')) {
        handleLogout();
        return;
    }
    document.getElementById('authGuestId').textContent =
        _currentGuestId ? `当前身份: 访客${_currentGuestId}` : '';
    document.getElementById('authModal').classList.remove('hidden');
    document.getElementById('authError').classList.add('hidden');
    document.getElementById('authError').textContent = '';
    document.getElementById('authForm').reset();
    setAuthMode('login');
}

function closeAuthModal() {
    document.getElementById('authModal').classList.add('hidden');
}

function setAuthMode(mode) {
    authMode = mode;
    if (mode === 'register') {
        document.getElementById('authModalTitle').textContent = '注册';
        document.getElementById('authModalSub').textContent = '注册后您的数据将永久保留并同步到账号';
        document.getElementById('authSubmitBtn').textContent = '注册';
        document.getElementById('authToggleText').textContent = '已有账号？';
        document.getElementById('authModal').querySelector('a[href="#"]').textContent = '登录';
    } else {
        document.getElementById('authModalTitle').textContent = '登录';
        document.getElementById('authModalSub').textContent = '登录后您的历史数据将永久保留';
        document.getElementById('authSubmitBtn').textContent = '登录';
        document.getElementById('authToggleText').textContent = '还没有账号？';
        document.getElementById('authModal').querySelector('a[href="#"]').textContent = '注册';
    }
}

function toggleAuthMode() {
    setAuthMode(authMode === 'login' ? 'register' : 'login');
}

async function handleAuth(event) {
    event.preventDefault();
    const email = document.getElementById('authEmail').value.trim();
    const password = document.getElementById('authPassword').value;
    const errorEl = document.getElementById('authError');
    const btn = document.getElementById('authSubmitBtn');

    btn.disabled = true;
    btn.textContent = '⏳ 处理中...';
    errorEl.classList.add('hidden');

    const endpoint = authMode === 'register' ? '/api/auth/register' : '/api/auth/login';
    try {
        const resp = await fetch(endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password }),
        });
        const data = await resp.json();
        if (resp.ok) {
            closeAuthModal();
            await checkAuthState();
        } else {
            errorEl.textContent = data.detail || '操作失败';
            errorEl.classList.remove('hidden');
        }
    } catch (e) {
        errorEl.textContent = '网络错误: ' + e.message;
        errorEl.classList.remove('hidden');
    } finally {
        btn.disabled = false;
        btn.textContent = authMode === 'register' ? '注册' : '登录';
    }
}

async function handleLogout() {
    try {
        await fetch('/api/auth/logout', { method: 'POST' });
        // After logout, a new anonymous cookie is set by middleware
        const resp = await fetch('/api/auth/me');
        if (resp.ok) {
            const user = await resp.json();
            _currentGuestId = user.user_id.substring(0, 6);
            const el = document.getElementById('userStatus');
            el.innerHTML = `👤 访客${_currentGuestId}`;
            el.title = '点击注册或登录';
            el.onclick = showAuthModal;
        }
    } catch (e) {
        console.error('Logout failed:', e);
    }
}

// ── Init ──────────────────────────────────────────────────────────────────
checkAuthState();



// ── Homepage State Persistence (sessionStorage) ──────────────────────────
const STORAGE_KEY = 'homepageState';

function saveHomepageState() {
    if (!currentTaskId && !urlInput.value.trim()) {
        sessionStorage.removeItem(STORAGE_KEY);
        return;
    }
    const state = {
        inputValue: urlInput.value,
        taskId: currentTaskId,
        allVideos: allVideos,
        selectedArray: Array.from(selectedIds),
        hasMore: hasMore,
        totalVideosBackend: totalVideosBackend,
        pageSizes: pageSizes,
        loadedPages: Array.from(loadedPages),
        currentPage: currentPage,
        taskHasMore: taskHasMore,
        taskTotal: taskTotal,
    };
    try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (e) {}
}

async function restoreHomepageState() {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    let saved;
    try { saved = JSON.parse(raw); } catch (e) { return; }
    if (!saved || !saved.inputValue) return;

    urlInput.value = saved.inputValue || '';
    if (!saved.taskId || !saved.allVideos || saved.allVideos.length === 0) return;

    currentTaskId = saved.taskId;
    allVideos = saved.allVideos || [];
    selectedIds = new Set(saved.selectedArray || []);
    hasMore = saved.hasMore || false;
    totalVideosBackend = saved.totalVideosBackend || 0;
    pageSizes = saved.pageSizes || {};
    loadedPages = new Set(saved.loadedPages || [1]);
    currentPage = saved.currentPage || 1;
    taskHasMore = saved.taskHasMore || false;
    taskTotal = saved.taskTotal || 0;

    updateStatus('selecting', '共 ' + (totalVideosBackend || allVideos.length) + ' 个视频');
    show(videoGrid);
    show(statusCard);
    updateToolbar();
    renderPage();
    connectWebSocket(currentTaskId);
}

window.addEventListener('beforeunload', saveHomepageState);

function getQueryParam(name) {
    return new URLSearchParams(window.location.search).get(name);
}

async function loadTaskFromHistory(taskId) {
    try {
        const resp = await fetch('/api/tasks/' + taskId);
        if (!resp.ok) return;
        const task = await resp.json();
        urlInput.value = task.url || '';
        currentTaskId = task.task_id;
        if (task.videos_found) {
            updateStatus(task.status || 'selecting', '共 ' + task.videos_found + ' 个视频');
        }
        show(statusCard);
        connectWebSocket(task.task_id);
    } catch (e) {
        console.warn('Failed to load task from history:', e);
    }
}

async function handleQueryParams() {
    const taskId = getQueryParam('task');
    const urlParam = getQueryParam('url');

    if (urlParam) {
        sessionStorage.removeItem(STORAGE_KEY);
        document.getElementById('urlInput').value = decodeURIComponent(urlParam);
        return;
    }
    if (taskId) {
        sessionStorage.removeItem(STORAGE_KEY);
        await loadTaskFromHistory(taskId);
        return;
    }
    await restoreHomepageState();
}

// Override handleSubmit to clear saved state when starting new task
(function() {
    const origSubmit = handleSubmit;
    handleSubmit = async function() {
        sessionStorage.removeItem(STORAGE_KEY);
        return origSubmit.apply(this, arguments);
    };
})();

// Run on load
handleQueryParams();
